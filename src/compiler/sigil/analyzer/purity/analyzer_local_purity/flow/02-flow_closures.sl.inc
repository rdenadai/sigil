    fn closure(self, frame: Frame) -> int64:
        self.flow.has_closures := true
        let arena = self.flow.arena
        let key = `{frame.index}`
        self.flow.functions.set(key, frame.index)
        let captured: list[int64] = []
        for cell in frame.captured:
            let part = arena.find(cell)
            if not captured.contains(part):
                captured.append(part)
        if captured.len() == 0:
            return arena.of_function(key)
        let value = arena.make()
        arena.get(value).functions.add(key)
        for index in 0..captured.len():
            let _ = arena.join(arena.field(value, `^{index}`), captured.get(index))
        return value

    fn scan_closure(self, outer: Frame, node: Node, module_name: string) -> int64:
        let lambda_body = node.kind == 'LambdaExpression'
        let name = lambda_body ? '<lambda>' : node.value
        let unit = self.units.get(module_name)
        let info = self.info(node, module_name)
        if (unit is not ModuleExports or info is not Annotation or node.children.len() < 3 or
            node.children.get(0).kind != 'Parameters' or unit.layouts.base(info.inferred) not in ['Callable', 'PureCallable', 'Lambda']):
            self.flow_failed := true
            return -1
        let params = node.children.get(0).children
        let types = unit.layouts.arguments(info.inferred)
        if types.len() != params.len() + 1:
            self.flow_failed := true
            return -1
        self.flow.has_closures := true
        let frame = self.flow.create(name)
        frame.around := outer.index
        frame.declared_pure := unit.layouts.base(info.inferred) == 'PureCallable'
        self.names.set(frame.index, name)
        let key = `{frame.index}`
        self.flow.functions.set(key, frame.index)
        let arguments: list[string] = []
        for index in 0..params.len():
            let parameter = params.get(index)
            arguments.append(parameter.value)
            self.parameter(frame, parameter, types.get(index), module_name)
        self.parameters.set(key, arguments)
        if not lambda_body:
            let result = types.get(params.len())
            let signature = Signature(name, node.token, params, types, result, [], GenericParameters())
            self.local_headers.set(key, signature)
            self.bind_name(outer, node, self.flow.arena.of_function(key), module_name, true, true)
        let previous = self.repeat()
        let body = node.children.get(2)
        if lambda_body:
            for child in body.children:
                self.give(frame, self.scan_value(frame, child, module_name))
        else:
            self.scan_statements(frame, body.children, module_name, true)
        self.flow.step := previous
        frame.done := true
        if frame.again >= 0:
            for result in frame.returns:
                let _ = self.flow.arena.join(frame.again, result)
        let value = self.closure(frame)
        if not lambda_body:
            self.bind_name(outer, node, value, module_name, true, true)
        return value

    fn lookup_cell(self, frame: Frame, key: string) -> Option[int64]:
        let current = frame
        loop true:
            let value = current.scope.get(key)
            if value is int64:
                let inner = frame
                loop value >= 0 and inner.index != current.index:
                    inner.captured.append(value)
                    inner := self.flow.frames.get(inner.around)
                return value
            if current.around < 0:
                break
            current := self.flow.frames.get(current.around)
        return None

    fn unfollowed(self, frame: Frame, held: list[int64], site: Cause, known: bool) -> int64:
        let arena = self.flow.arena
        let result = arena.collapse(arena.make(opaque=true))
        for cell in held:
            if cell < 0:
                continue
            for part in arena.reachable(cell):
                for root in self.flow.roots_of(part):
                    let _ = arena.join(result, self.flow.outside(root))
            if arena.get(cell).roots.len() == 0:
                let _ = arena.join(result, cell)
        if not known:
            return arena.join(result, self.unknown())
        let why = Cause { ...site, text: 'calls code that can change its result later' }
        self.flow.write(frame, result, why, path=['**'], given=false)
        return arena.find(result)

    fn decide(self, call: ValueCall) -> bool:
        let arena = self.flow.arena
        let frame = self.flow.frames.get(call.frame)
        let cell = arena.get(call.value)
        let before_count = call.seen.len()
        let replaced = cell.lent and (frame.yielded >= 0 or frame.captured.len() > 0)
        if (arena.open_value(call.value) or replaced) and call.seen.add(''):
            let held = [...call.arguments, call.value]
            if not call.promised:
                let tick = '`'
                let empty = '{}'
                let help = `Write the type of '{call.name}' as {tick}Callable[...] & {empty}{tick}`
                let why = `calls '{call.name}', whose type does not end with {tick}& {empty}{tick}`
                frame.facts.add(Fact { kind: 'unknown' }, Cause { ...call.site, text: why, help: help })
                self.flow.leak(frame, held, Cause { ...call.site, text: `gives it to '{call.name}', which can change it` })
            if call.result >= 0:
                let known = false
                for root in cell.roots:
                    known := known or root.kind == 'parameter'
                let _ = arena.join(call.result, self.unfollowed(frame, held, call.site, known))
        if not call.seen.contains(''):
            for key in cell.functions.clone():
                if not call.seen.add(key):
                    continue
                let names = self.parameters.get(key)
                let index = self.flow.functions.get(key)
                if names is not list[string] or index is not int64 or names.len() != call.arguments.len():
                    self.flow_failed := true
                    return false
                let callee = self.flow.frames.get(index)
                let arguments: map[string, int64] = {}
                for position in 0..names.len():
                    arguments.set(names.get(position), call.arguments.get(position))
                let message = callee.name == '<lambda>' ? 'calls a lambda' : `calls '{callee.name}'`
                let cause = Cause { ...call.site, text: message, callee: key }
                let invocation = LocalCall(index, arguments, cause)
                invocation.recursive := not callee.done
                invocation.late := call.late
                frame.local_calls.append(invocation)
                if invocation.recursive:
                    for name, value in arguments:
                        let _ = arena.join(callee.parameters.get(name, -1), value)
                    if callee.again < 0:
                        callee.again := arena.make()
                    let _ = arena.join(call.result, callee.again)
                else:
                    invocation.result := arena.make(opaque=true)
                    let _ = arena.join(call.result, invocation.result)
        return before_count != call.seen.len()

    fn call_value(self, frame: Frame, node: Node, info: Annotation, arguments: list[int64], module_name: string) -> int64:
        let key = `{info.binding_index}`
        let value = self.lookup_cell(frame, key)
        let binding = self.binding(info.binding_index, module_name)
        let unit = self.units.get(module_name)
        if (value is None and binding is Binding and unit is ModuleExports and info.binding_index < frame.capture_floor and
            unit.layouts.base(binding.type_name) == 'PureCallable' and
            unit.layouts.arguments(binding.type_name).len() == arguments.len() + 1):
            if not self.mutable_part(info.inferred, unit, {}):
                return -1
            return self.unfollowed(frame, arguments, self.reason(node, module_name, `calls '{node.value}'`), true)
        if (self.collecting_writers and value is None and binding is Binding and unit is ModuleExports and
            unit.layouts.is_callable_kind(binding.type_name)):
            let why = self.reason(node, module_name, `calls '{node.value}'`)
            self.flow.leak(frame, arguments, why)
            return self.can_change(info.inferred) ? self.unfollowed(frame, arguments, why, false) : -1
        if value is not int64 or value < 0 or binding is not Binding or unit is not ModuleExports:
            self.flow_failed := true
            return -1
        let supplied = arguments
        if info.reference_module == '@local-function':
            # The default is a call in the defining scope. Its effects reach
            # the caller only when this particular call omits the argument.
            let functions = self.flow.arena.get(value).functions
            if functions.len() != 1:
                self.flow_failed := true
                return -1
            for target in functions:
                let header = self.local_headers.get(target)
                let index = self.flow.functions.get(target)
                if header is not Signature or index is not int64:
                    self.flow_failed := true
                    return -1
                let outer = self.flow.frames.get(index).around
                let given = self.bind_arguments(frame, node, module_name, header, arguments, self.type_arguments, outer)
                supplied := []
                for parameter in header.parameters:
                    supplied.append(given.get(parameter.value, -1))
        let declared = unit.layouts.arguments(binding.type_name)
        if declared.len() != supplied.len() + 1:
            self.flow_failed := true
            return -1
        let site = self.reason(node, module_name, `calls '{node.value}'`)
        let call = ValueCall(frame.index, value, supplied, site, node.value)
        call.promised := unit.layouts.base(binding.type_name) == 'PureCallable'
        if self.mutable_part(info.inferred, unit, {}):
            call.result := self.flow.arena.make(opaque=true)
        self.value_calls.append(call)
        let _ = self.decide(call)
        return call.result

    fn finish_flow(self) -> None:
        let known: int64 = -1
        let changes: int64 = -1
        loop changes != self.flow.arena.changes or known != self.flow.known():
            changes := self.flow.arena.changes
            known := self.flow.known()
            self.flow.lend()
            let changed = true
            loop changed and not self.flow_failed:
                changed := false
                for call in self.value_calls:
                    let found = self.decide(call)
                    changed := changed or found
            self.flow.finish()
