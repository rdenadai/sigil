    # The compiler invokes methods implicitly when it shows a value, compares
    # elements, or re-indexes keys after a copy. The receiver can be a subclass.
    fn core_operation(self, protocol_name: string, name: string) -> bool:
        return ((name == 'to_string' and protocol_name == CORE_STRINGABLE) or
                (name == 'equals' and protocol_name in [CORE_EQUATABLE, CORE_HASHABLE, CORE_COMPARABLE]) or
                (name == 'hash' and protocol_name == CORE_HASHABLE) or
                (name == 'compare' and protocol_name == CORE_COMPARABLE))

    fn core_call(self, frame: Frame, site: Node, module_name: string, owner: ClassLayout, method: ClassMethod,
                 cells: list[int64], overriding: bool = false, receiver_kind: string = '', bound_type: string = '',
                 description: string = '') -> int64:
        let signature = method.signature
        let offset: int64 = method.is_static ? 0 : 1
        if method.derived != '' and signature.name in ['add', 'negate', 'subtract', 'clone', 'equals', 'hash', 'compare', 'to_string']:
            return self.derived_operation(frame, site, module_name, owner, signature.name, receiver_kind, cells)
        if method.is_abstract or method.derived != '' or cells.len() != signature.parameters.len() + offset:
            self.flow_failed := true
            return -1
        let arguments: map[string, int64] = {}
        if not method.is_static:
            arguments.set('self', cells.get(0))
        for index in 0..signature.parameters.len():
            arguments.set(signature.parameters.get(index).value, cells.get(index + offset))
        let display = `{owner.node.value}.{signature.name}`
        let verb = overriding ? 'can call the override' : 'calls'
        let text = description == '' ? `{verb} '{display}'` : description
        let types: map[string, string] = {}
        if owner.generics.names.len() > 0:
            let unit = self.units.get(module_name)
            if unit is not ModuleExports:
                self.flow_failed := true
                return -1
            let projected = unit.layouts.class_as(receiver_kind, owner.name)
            if projected == '':
                # An unbound generic subclass can choose any type at run time.
                frame.facts.add(Fact { kind: 'unknown' }, self.reason(site, module_name, text))
                return -1
            types := unit.layouts.class_bindings(projected)
            let names: list[string] = []
            for parameter in owner.generics.names:
                let actual = types.get(`${parameter}`, '')
                if actual == '':
                    self.flow_failed := true
                    return -1
                names.append(unit.layouts.shown(actual, source_types=true))
            let label = ', '.join(names)
            text := `{text} with {label}`
        let callee = self.scan_body(signature, owner.module_name, owner.name, types)
        let cause = self.reason(site, module_name, text, `{callee.index}`)
        let call = LocalCall(callee.index, arguments, Cause { ...cause, bound_type: bound_type })
        call.created := signature.name == 'new'
        call.result := self.flow.arena.make(opaque=true, fresh=callee.done ? self.flow.step : -1)
        self.link_call(frame, callee, call)
        return call.result

    fn fully_handled(self, identity: string) -> bool:
        for unit in self.units.values():
            let definition = unit.effect_catalog.get(identity)
            if definition is EffectOperations:
                for name in definition.operations.keys():
                    let operation = `{identity}.{name}`
                    let found = false
                    for handler in self.handled:
                        if handler.contains(operation):
                            found := true
                            break
                    if not found:
                        return false
                return definition.operations.len() > 0
        return false

    fn link_call(self, frame: Frame, callee: Frame, call: LocalCall) -> None:
        # Handler coverage belongs to this call site. Another call to
        # the same body can be outside the handler. Writes, returns and
        # aliases are still propagated even for fully handled effects.
        for identity in callee.required_effects:
            if self.fully_handled(identity):
                call.covered_effects.add(identity)
            else:
                let text = `{call.site.text}, which has the effect '{identity}'`
                frame.facts.add(Fact { kind: 'effect', subject: identity }, Cause { ...call.site, text: text, callee: '' })
        # A named recursive function gets a distinct argument set on each
        # turn. Resolve the unfinished result in join_calls, without merging
        # fresh arguments into the outer parameter as for a shared closure.
        frame.local_calls.append(call)
        self.connect_result(callee, call)
        # A write to a freshly initialized field precedes any later alias
        # of that field. Only defer facts still missing from a recursive call.
        if callee.done and not self.flow_failed:
            self.flow.apply_local_call(frame, call)

    # The next expression can immediately assign through a returned alias.
    # Apply the known paths now. The fixed point fills in later discoveries.
    fn connect_result(self, callee: Frame, call: LocalCall) -> None:
        if not callee.done or self.flow_failed:
            return
        let _ = self.flow.settle(callee)
        let facts = self.flow.summary(callee)
        call.structure := facts
        let _ = self.flow.apply_structure(facts, call.arguments, call.result)

    fn derived_operation(self, frame: Frame, site: Node, module_name: string, owner: ClassLayout,
                          name: string, kind: string, cells: list[int64]) -> int64:
        let unit = self.units.get(module_name)
        let arena = self.flow.arena
        let result = arena.make()
        if unit is not ModuleExports or owner.bases.len() != 0 or self.derived_calls.contains(kind):
            self.flow_failed := true
            return result
        self.derived_calls.add(kind)
        let bindings = unit.layouts.class_bindings(kind)
        for part in owner.derived_fields:
            let field = owner.fields.get(part)
            if field is not ClassField:
                self.flow_failed := true
                break
            let field_kind = unit.layouts.substitute(field.kind, bindings)
            let args: list[int64] = []
            for item in cells:
                args.append(item < 0 ? -1 : arena.field(item, part))
            if name == 'equals' and args.len() == 2:
                self.compare(frame, site, module_name, field_kind, args.get(0), args.get(1))
            else:
                let description = ''
                if name in ['add', 'subtract', 'negate'] and field.kind.contains('$'):
                    let actual = unit.layouts.shown(field_kind, source_types=true)
                    description := `calls '{owner.node.value}.{name}' with {actual}`
                let computed = self.operate(frame, site, module_name, field_kind, name, args, description=description)
                if name in ['clone', 'add', 'subtract', 'negate']:
                    let _ = arena.join(arena.field(result, part), computed)
        self.derived_calls.remove(kind)
        return result

    fn text_parts(self, kind: string, unit: ModuleExports) -> list[string]:
        let family = unit.layouts.base(kind)
        if family not in ['Option', 'Result', 'Union', 'map', 'array', 'tuple', 'tuple...', 'list', 'set', 'any', 'all']:
            return []
        let members = unit.layouts.arguments(kind)
        if family == 'array':
            return [members.get(0)]
        return members

    fn key_type(self, kind: string, unit: ModuleExports) -> string:
        if unit.layouts.base(kind) in ['map', 'set']:
            return unit.layouts.arguments(kind).get(0)
        return ''

    fn operate(self, frame: Frame, site: Node, module_name: string, kind: string, operation: string,
               cells: list[int64], argument: string = '', description: string = '') -> int64:
        let unit = self.units.get(module_name)
        let arena = self.flow.arena
        let result = arena.make()
        if unit is not ModuleExports or kind == '':
            self.flow_failed := true
            return result
        if self.structural(kind, unit, {}) or unit.layouts.base(kind) == 'Matrix':
            return result
        # A type parameter can stand for the entire container, or just
        # an element. Keep the first substituted type on that path.
        let bound_type = argument
        if bound_type == '' and self.type_arguments.values().contains(kind):
            bound_type := kind
        let family = unit.layouts.base(kind)
        let members = self.text_parts(kind, unit)
        if members.len() > 0:
            for index in 0..members.len():
                let parts: list[int64] = []
                for cell in cells:
                    let part = cell
                    if cell >= 0 and family not in ['Option', 'Result', 'Union']:
                        part := arena.field(cell, family == 'tuple' ? `{index}` : '*')
                    parts.append(part)
                let inner = self.operate(frame, site, module_name, members.get(index), operation, parts, bound_type)
                if operation == 'clone':
                    let _ = arena.join(arena.field(result, '*'), inner)
            return result
        if kind.starts_with('$'):
            frame.facts.add(Fact { kind: 'bound', subject: kind, method: operation },
                            self.reason(site, module_name, `calls '{kind}.{operation}'`))
            self.flow.leak(frame, cells, self.reason(site, module_name, `calls '{kind}.{operation}', which can change it`),
                           kind, operation)
            return result
        let layout = self.classes.get(family)
        let interface_layout = unit.layouts.protocol_layout(kind)
        if interface_layout is RecordLayout:
            let required = interface_layout.methods.get(operation)
            if required is ClassMethod and required.signature.pure:
                return result
        if layout is not ClassLayout and interface_layout is not RecordLayout:
            # A record or an enum cannot hold an object, so no method of one runs.
            if unit.layouts.get(kind) is RecordLayout or unit.layouts.enum_type(kind) is EnumLayout:
                return result
            self.flow_failed := true
            return result
        let seen: set[string] = {}
        for concrete in self.classes.values():
            if concrete.is_abstract:
                continue
            if layout is ClassLayout:
                if not concrete.order.contains(family):
                    continue
            else if unit.layouts.value_conformance(concrete.self_kind, kind, GenericParameters()) != '':
                continue
            # A module can be specialized with a class known only to its
            # caller. Resolve the method in the class's defining module.
            let source = self.units.get(concrete.module_name)
            if source is not ModuleExports:
                self.flow_failed := true
                return result
            if not source.layouts.has_core_method(concrete.self_kind, operation, allow_user_effects=true):
                continue
            for name in concrete.order:
                let owner = self.classes.get(name)
                if owner is not ClassLayout:
                    self.flow_failed := true
                    return result
                let method = owner.methods.get(operation)
                if method is ClassMethod:
                    if seen.add(owner.name):
                        let value = self.core_call(frame, site, module_name, owner, method, cells, receiver_kind=kind,
                                                   bound_type=bound_type, description=description)
                        if operation in ['clone', 'add', 'subtract', 'negate', 'multiply', 'divide']:
                            let _ = arena.join(result, value)
                    break
        return result

    fn compare(self, frame: Frame, site: Node, module_name: string, kind: string, left: int64, right: int64,
               argument: string = '') -> None:
        let _ = self.operate(frame, site, module_name, kind, 'equals', [left, right], argument)
        let _ = self.operate(frame, site, module_name, kind, 'equals', [right, left], argument)
        self.copy_keys(frame, site, module_name, kind, left, argument)
        self.copy_keys(frame, site, module_name, kind, right, argument)

    fn look_up(self, frame: Frame, site: Node, module_name: string, kind: string, element: int64, value: int64,
               argument: string = '') -> None:
        let _ = self.operate(frame, site, module_name, kind, 'hash', [element], argument)
        let _ = self.operate(frame, site, module_name, kind, 'hash', [value], argument)
        self.compare(frame, site, module_name, kind, element, value, argument)

    fn copy_keys(self, frame: Frame, site: Node, module_name: string, kind: string, value: int64, argument: string = '') -> None:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports or self.structural(kind, unit, {}):
            return
        if kind.starts_with('$'):
            let _ = self.operate(frame, site, module_name, kind, 'copy()', [value])
        let bound = argument == '' and self.type_arguments.values().contains(kind) ? kind : argument
        let key = self.key_type(kind, unit)
        if key != '':
            let keys = value >= 0 ? self.flow.arena.field(value, '*') : -1
            self.look_up(frame, site, module_name, key, keys, keys, bound)
        for member in self.text_parts(kind, unit):
            let part = value >= 0 ? self.flow.arena.collapse(value) : -1
            self.copy_keys(frame, site, module_name, member, part, bound)

    # A failed assertion of a comparison formats its operands, after comparing them.
    fn scan_assertion(self, frame: Frame, condition: Node, module_name: string) -> int64:
        if condition.kind == 'Parenthesized':
            return self.scan_assertion(frame, condition.children.get(0), module_name)
        let operators: list[Node] = []
        let operands: list[Node] = []
        if condition.kind == 'ChainedComparisonExpression':
            operators := condition.children.get(0).children
            operands := condition.children.get(1).children
        else if condition.token.kind in ['==', '!=', '<', '<=', '>', '>='] and condition.children.len() == 2:
            operators := [condition]
            operands := condition.children
        else:
            return self.scan_value(frame, condition, module_name)
        let cells: list[int64] = []
        let kinds: list[string] = []
        for operand in operands:
            cells.append(self.scan_value(frame, operand, module_name))
            kinds.append(self.kind(operand, module_name))
        for index in 0..operators.len():
            self.compare_operands(frame, condition, module_name, operators.get(index).token.kind,
                                  kinds.get(index), kinds.get(index + 1), cells.get(index), cells.get(index + 1))
        for index in 0..operands.len():
            let _ = self.operate(frame, operands.get(index), module_name, kinds.get(index), 'to_string', [cells.get(index)])
        return -1

    # Comparing with None reads only the presence tag. With different
    # operand types either value can supply an equality or ordering method.
    fn compare_operands(self, frame: Frame, node: Node, module_name: string, operator: string, left_kind: string,
                        right_kind: string, left: int64, right: int64) -> None:
        if left_kind == 'none' or right_kind == 'none':
            return
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            self.flow_failed := true
            return
        let kinds = [left_kind]
        if left_kind != right_kind:
            kinds.append(right_kind)
        for kind in kinds:
            let first = left
            let second = right
            if left_kind != right_kind:
                if self.structural(kind, unit, {}):
                    continue
                first := left < 0 ? -1 : self.flow.arena.collapse(left)
                second := right < 0 ? -1 : self.flow.arena.collapse(right)
            if operator in ['==', '!=']:
                self.compare(frame, node, module_name, kind, first, second)
            else:
                let _ = self.operate(frame, node, module_name, kind, 'compare', [first, second])

    fn scan_operator(self, frame: Frame, node: Node, module_name: string) -> int64:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            self.flow_failed := true
            return -1
        let test = self.info(node, module_name)
        if node.token.kind == 'IS' and test is Annotation and test.reference_module == '@type-test':
            # The right operand is a type, never an expression to execute.
            let _ = self.scan_value(frame, node.children.get(0), module_name)
            return -1
        if node.kind == 'UnaryExpression' and node.token.kind in ['++', '--']:
            self.assign(frame, node, -1, module_name, false)
            return -1
        let cells: list[int64] = []
        let types: list[string] = []
        for child in node.children:
            if child.kind != 'TemplateText':
                let value = self.scan_value(frame, child, module_name)
                let kind = self.kind(child, module_name)
                cells.append(value)
                types.append(kind)
                if node.kind == 'StringTemplate' or node.kind == 'CastExpression' and node.value in ['string', 'STRING']:
                    let site = node.kind == 'CastExpression' ? node : child
                    let _ = self.operate(frame, site, module_name, kind, 'to_string', [value])
        if node.kind == 'StringTemplate' or node.kind == 'CastExpression' and node.value in ['string', 'STRING']:
            return -1
        let operation = self.info(node, module_name)
        if (operation is Annotation and operation.reference_module in
            ['@generic-arithmetic', '@class-arithmetic', '@record-arithmetic'] and types.len() > 0):
            return self.operate(frame, node, module_name, types.get(0), operation.reference_name, cells)
        if node.kind in ['BinaryExpression', 'LogicalExpression'] and cells.len() == 2:
            let left = cells.get(0)
            let right = cells.get(1)
            let kind = types.get(0)
            if node.token.kind == 'IS':
                # Identity and absence tests never dispatch to equals().
                return -1
            if node.token.kind in ['==', '!=', '<', '<=', '>', '>=']:
                self.compare_operands(frame, node, module_name, node.token.kind, kind, types.get(1), left, right)
                return -1
            if node.token.kind == 'IN' or node.value == 'not in':
                let info = self.info(node, module_name)
                if info is Annotation and info.reference_module == '@class-membership':
                    let _ = self.virtual_call(frame, node, module_name, types.get(1), 'contains', [right, left],
                                              declared=info.reference_name)
                    return -1
                let key = self.key_type(types.get(1), unit)
                let element = right >= 0 ? self.flow.arena.field(right, '*') : -1
                if key != '':
                    self.look_up(frame, node, module_name, key, element, left)
                else:
                    self.compare(frame, node, module_name, kind, element, left)
                return -1
        if unit.layouts.base(self.kind(node, module_name)) == 'Matrix':
            return self.flow.arena.make(fresh=self.flow.step)
        for kind in types:
            if self.can_change(kind):
                self.flow_failed := true
        return -1
