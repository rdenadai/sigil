    fn give(self, frame: Frame, value: int64) -> None:
        if value >= 0:
            frame.returns.append(value)

    # A constructor result such as E[list[U]] refines the outer parameter
    # T to list[U] inside this arm. U is fresh per site, so retain the
    # equation for resolving its implicit operations at specialization.
    fn remember_variant_parts(self, unit: ModuleExports, root: string, pattern: string, part: string) -> None:
        if part.starts_with('$__variant_'):
            # Recursive calls can refine an already projected parameter.
            # Collapse that second projection to the outer condition.
            let (whole, prior) = self.variant_parts.get(root) ?? (root, '')
            self.variant_parts.set(part, (whole, prior == '' ? pattern : '@inside'))
        else if part.contains('$__variant_'):
            for child in unit.layouts.arguments(part):
                self.remember_variant_parts(unit, root, pattern, child)

    fn scan_match(self, frame: Frame, node: Node, module_name: string) -> int64:
        let subject = self.scan_value(frame, node.children.get(0), module_name)
        let result: int64 = -1
        for index in 1..node.children.len():
            let arm = node.children.get(index)
            let pattern = arm.children.get(0)
            let info = self.info(pattern, module_name)
            if info is Annotation and info.inferred.contains('$__variant_'):
                let unit = self.units.get(module_name)
                let equations: map[string, string] = {}
                if unit is ModuleExports and unit.layouts.solve_variant_equations(self.kind(node.children.get(0), module_name), info.inferred, equations):
                    for root, template in equations:
                        self.remember_variant_parts(unit, root, template, template)
            self.bind_pattern(frame, pattern, subject, module_name, true)
            for part in 1..arm.children.len():
                let value = self.scan_value(frame, arm.children.get(part), module_name)
                if part == arm.children.len() - 1:
                    result := self.flow.arena.join(result, value)
        return result

    fn consume(self, frame: Frame, node: Node, value: int64, module_name: string) -> None:
        let site = self.reason(node, module_name, 'reads from an iterator, which moves it')
        let cause = Cause { ...site, help: 'Take a list and make the iterator in the function' }
        self.flow.write(frame, value, cause, stores=false)

    fn iterator_cell(self, source: int64, entries: bool = false) -> int64:
        let arena = self.flow.arena
        let iterator = arena.make(fresh=self.flow.step)
        if source >= 0:
            let item = arena.field(iterator, '*')
            # A map yields a new entry. The key and value alias the
            # original element, but the entry itself is fresh.
            let inner = entries ? arena.field(item, '*') : item
            let _ = arena.join(inner, arena.field(source, '*'))
        return iterator

    # Iterator stages consume the source now, but lazy callbacks can
    # observe aliases established between the creation and use of a stream.
    fn scan_stage(self, frame: Frame, node: Node, operation: Node, source: Node, module_name: string,
                  values: list[int64]) -> int64:
        let name = operation.value
        let unit = self.units.get(module_name)
        let count: int64 = name == 'reduce' ? 3 : 2
        if unit is not ModuleExports or values.len() != count or self.flow_failed:
            self.flow_failed := true
            return -1
        let arena = self.flow.arena
        let stream = values.get(0)
        let family = unit.layouts.base(self.kind(source, module_name))
        if family == 'Iterator' and stream >= 0:
            self.consume(frame, node, stream, module_name)
        let item = stream >= 0 ? arena.field(stream, '*') : -1
        let callback = operation.children.get(self.argument_count(operation) - 1)
        let kind = self.kind(callback, module_name)
        let parts = unit.layouts.arguments(kind)
        if parts.len() != count:
            self.flow_failed := true
            return -1
        let callback_cell = values.get(count - 1)
        let shown = callback.kind == 'Identifier' ? callback.value : 'the callback'
        let arguments: list[int64] = []
        if name == 'reduce':
            arguments.append(values.get(1))
        arguments.append(item)
        let value = self.invoke_callback(frame, node, module_name, kind, callback_cell, arguments, shown,
                                         parts.get(count - 1), name in ['transform', 'filter'])
        if name == 'reduce':
            return arena.join(values.get(1), value)
        if name == 'each':
            return -1
        let result = arena.make()
        let _ = arena.join(arena.field(result, '*'), name == 'filter' ? item : value)
        return result

    # sum, some, every, and min and max of one argument read every item of their source now.
    fn scan_reduction(self, frame: Frame, node: Node, module_name: string, values: list[int64]) -> int64:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports or values.len() == 0 or self.flow_failed:
            self.flow_failed := true
            return -1
        let family = unit.layouts.base(self.kind(node.children.get(0), module_name))
        if family not in ['list', 'array', 'set', 'range', 'tuple...', 'Iterator']:
            self.flow_failed := true
            return -1
        let source = values.get(0)
        if family == 'Iterator' and source >= 0:
            self.consume(frame, node, source, module_name)
        let item = source >= 0 ? self.flow.arena.field(source, '*') : -1
        if values.len() == 2:
            let callback = node.children.get(self.argument_count(node) - 1)
            let shown = callback.kind == 'Identifier' ? callback.value : 'the callback'
            let _ = self.invoke_callback(frame, node, module_name, self.kind(callback, module_name), values.get(1),
                                         [item], shown, 'bool', false)
        if node.value not in ['min', 'max']:
            return -1
        let info = self.info(node, module_name)
        if info is Annotation and item >= 0:
            let _ = self.operate(frame, node, module_name, self.resolved_type(info.variant, module_name), 'compare', [item, item])
        return item

    fn invoke_callback(self, frame: Frame, node: Node, module_name: string, kind: string, callback_cell: int64,
                       arguments: list[int64], shown: string, returned: string, late: bool) -> int64:
        let arena = self.flow.arena
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            self.flow_failed := true
            return -1
        let target = callback_cell < 0 ? arena.make(opaque=true) : callback_cell
        let site = self.reason(node, module_name, `calls '{shown}'`)
        let call = ValueCall(frame.index, target, arguments, site, shown)
        call.promised := unit.layouts.base(kind) == 'PureCallable'
        call.late := late
        if self.can_change(returned):
            call.result := arena.make()
        self.value_calls.append(call)
        let _ = self.decide(call)
        return call.result

    fn scan_for(self, frame: Frame, node: Node, module_name: string) -> None:
        let unit = self.units.get(module_name)
        let source = node.children.get(1)
        let value = self.scan_value(frame, source, module_name)
        if unit is not ModuleExports:
            self.flow_failed := true
            return
        let family = unit.layouts.base(self.kind(source, module_name))
        if family == 'Iterator' and value >= 0:
            self.consume(frame, source, value, module_name)
        if family not in ['range', 'list', 'map', 'set', 'array', 'string', 'Iterator']:
            self.flow_failed := true
            return
        let element = value >= 0 ? self.flow.arena.field(value, '*') : -1
        let names = node.children.get(0).children
        for index in 0..names.len():
            let target = names.get(index)
            let counter = names.len() == 2 and index == 0 and family != 'map'
            if target.kind != 'WildcardPattern' and target.value != '_':
                self.bind_name(frame, target, counter ? -1 : element, module_name, true, false)
        let previous = self.repeat()
        let _ = self.scan_value(frame, node.children.get(2), module_name)
        self.flow.step := previous

    fn scan_try(self, frame: Frame, node: Node, module_name: string) -> int64:
        let arena = self.flow.arena
        if node.kind == 'TryExpression':
            let source = node.children.get(0)
            let value = self.scan_value(frame, source, module_name)
            let kind = self.kind(source, module_name)
            let unit = self.units.get(module_name)
            if unit is ModuleExports:
                let family = unit.layouts.base(kind)
                if family == 'Option' or family == 'Result' and not self.can_change(unit.layouts.arguments(kind).get(1)):
                    return value
            if self.caught.len() == 0:
                self.give(frame, value)
            else:
                let _ = arena.join(self.caught.get(self.caught.len() - 1), value)
            return value
        let caught = arena.make()
        self.caught.append(caught)
        let _ = self.scan_value(frame, node.children.get(0), module_name)
        let _ = self.caught.pop()
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if clause.kind == 'FinallyClause':
                self.scan_statements(frame, clause.children, module_name, false)
            else:
                if clause.children.len() > 1:
                    self.bind_pattern(frame, clause.children.get(0), caught, module_name, true)
                let _ = self.scan_value(frame, clause.children.get(clause.children.len() - 1), module_name)
        return -1

    fn operation_name(self, operation: Node, module_name: string) -> string:
        let unit = self.units.get(module_name)
        let effect_name = operation.value
        if unit is ModuleExports:
            effect_name := unit.layouts.effect_names.get(effect_name, effect_name)
        let name = operation.children.get(0).value
        return `{effect_name}.{name}`

    fn unknown(self) -> int64:
        return self.flow.outside(AliasRoot { kind: 'outside', owner: '' })

    fn scan_handle(self, frame: Frame, node: Node, module_name: string) -> int64:
        let arena = self.flow.arena
        let covered: set[string] = {}
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            covered.add(self.operation_name(clause.children.get(clause.children.len() - 2), module_name))
        self.handled.append(covered)
        let previous = self.repeat()
        let result = arena.make()
        let _ = arena.join(result, self.scan_value(frame, node.children.get(0), module_name))
        let _ = self.handled.pop()
        self.handles.append(result)
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            let end = clause.children.len() - 2
            for target in clause.children.get(end + 1).children:
                if target.value != '_':
                    self.bind_name(frame, target, self.unknown(), module_name, true, false)
            let outer = frame.returns
            frame.returns := []
            for part in 0..end:
                let value = self.scan_value(frame, clause.children.get(part), module_name)
                if part == end - 1:
                    self.give(frame, value)
            for value in frame.returns:
                let _ = arena.join(result, value)
            frame.returns := outer
        let _ = self.handles.pop()
        self.flow.step := previous
        return arena.find(result)

    fn scan_transfer(self, frame: Frame, node: Node, module_name: string) -> int64:
        let handled_value = self.handles.len() == 0 ? -1 : self.handles.get(self.handles.len() - 1)
        let values: list[int64] = []
        for child in node.children:
            if child.kind == 'OperationReference':
                let operation = self.operation_name(child, module_name)
                let covered = false
                for handler in self.handled:
                    covered := covered or handler.contains(operation)
                if not covered:
                    let unit = self.units.get(module_name)
                    let identity = unit is ModuleExports ? unit.layouts.effect_names.get(child.value, child.value) : child.value
                    frame.facts.add(Fact { kind: 'effect', subject: identity },
                                    self.reason(node, module_name, `performs '{operation}'`))
                let action = `gives it to the handler of '{operation}', which can change it`
                self.flow.leak(frame, values, self.reason(node, module_name, action))
                return self.can_change(self.kind(node, module_name)) ? self.unknown() : -1
            let value = self.scan_value(frame, child, module_name)
            values.append(value)
            if node.kind == 'AbortExpression':
                if handled_value >= 0:
                    let _ = self.flow.arena.join(handled_value, value)
                else:
                    self.give(frame, value)
        if node.kind == 'ResumeExpression':
            let cause = self.reason(node, module_name, 'gives it to the code that performed the effect, which can change it')
            self.flow.leak(frame, values, cause)
            return handled_value >= 0 ? handled_value : self.unknown()
        return -1
