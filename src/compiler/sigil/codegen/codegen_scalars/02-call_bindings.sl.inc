    fn pipe_expression(self, node: Node) -> Result[Operand, CodegenError]:
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        if info is not Annotation or info.reference_module not in ['@pipe-call', '@pipe-member', '@pipe-expression']:
            return Err(unsupported(node))
        let value = node.children.get(0)
        let stage = node.children.get(1)
        if info.reference_module == '@pipe-expression':
            return self.expression(replace_pipe_placeholder(stage, value))
        let token = info.reference_module == '@pipe-member' ? stage.token : node.token
        return self.expression(self.pipe_invocation(stage, value, token))

    fn pipe_invocation(self, stage: Node, value: Node, token: Token) -> Node:
        # Match the synthetic call shape and source keys annotated by the analyzer.
        if stage.kind == 'ReceiverMember' and stage.children.len() == 2:
            let selector = stage.children.get(1)
            let call = self.pipe_invocation(selector, value, selector.token)
            return Node(stage.kind, stage.value, stage.token, [stage.children.get(0), call])
        if stage.kind == 'ClassMemberAccess' and stage.children.len() == 1:
            let next = stage.children.get(0)
            return Node(stage.kind, stage.value, stage.token, [self.pipe_invocation(next, value, next.token)])
        let arguments: list[Node] = [value]
        for part in stage.children:
            arguments.append(part)
        return Node(stage.kind == 'IndexedCall' ? stage.kind : 'CallExpression', stage.value, token, arguments)

    fn hold_argument(self, value: Operand) -> Operand:
        if self.needs_storage(value.kind):
            self.hold_temporary(Operand { ...value, value: self.retain(value), owned: true })
        return Operand { ...value, owned: false }

    # Evaluate all sources, including empty tuples, before invoking a builtin.
    # Keep borrowed values alive across later mutations and early returns.
    fn builtin_operands(self, node: Node, iterate: string = '', origins: Option[list[Node]] = None) -> Result[list[Operand], CodegenError]:
        let values: list[Operand] = []
        for child in node.children:
            if child.kind == 'TypeArguments':
                continue
            if child.kind != 'SpreadExpression':
                try self.push_builtin_operand(values, child, iterate)
                if origins is list[Node]:
                    origins.append(child)
                continue
            let source = child.children.get(0)
            if source.kind == 'TupleLiteral':
                for item in source.children:
                    try self.push_builtin_operand(values, item, iterate)
                    if origins is list[Node]:
                        origins.append(item)
                continue
            let aggregate = self.hold_argument(try self.expression(source))
            if not fixed_tuple_kind(aggregate.kind):
                return Err(unsupported(child))
            let parts = tuple_parts(aggregate.kind)
            for index in 0..parts.len():
                let value = self.output(`extractvalue {self.layouts.llvm_type(aggregate.kind)} {aggregate.value}, {index}`)
                let item = Operand { kind: parts.get(index), value: value }
                if iterate != '' and values.len() == 0:
                    values.append(self.hold_argument(try self.iterator_operand(item, iterate, source)))
                else:
                    values.append(item)
                if origins is list[Node]:
                    origins.append(source)
        return Ok(values)

    # Capture a collection's iterator before the count or callback can mutate it.
    fn push_builtin_operand(self, values: list[Operand], child: Node, iterate: string) -> Result[None, CodegenError]:
        let value = (iterate != '' and values.len() == 0 ? try self.source_iterator(child, iterate) :
                     try self.expression(child))
        values.append(self.hold_argument(value))
        return Ok(None)

    fn unary_operand(self, node: Node) -> Result[Operand, CodegenError]:
        if node.children.len() == 1 and node.children.get(0).kind != 'SpreadExpression':
            return self.expression(node.children.get(0))
        let start = self.managed_slots.len()
        let values = try self.builtin_operands(node)
        if values.len() != 1:
            return Err(unsupported(node))
        let operand = values.get(0)
        let retained = self.retain(operand)
        self.release_temporaries(start)
        return Ok(Operand { ...operand, value: retained, owned: self.needs_storage(operand.kind) })

    fn call_arguments(self, node: Node, signature: Signature, scope: string, callee: string,
                      receiver: Operand = Operand { kind: '', value: '' }, implicit_parent: Option[LoweredClass] = None,
                      forward_parameters: bool = false, bindings: map[string, string] = {},
                      forwarded: map[string, Operand] = {}, closure_environment: string = '',
                      distributed: set[int64] = {}) -> Result[list[Operand], CodegenError]:
        let values: list[Operand] = []
        let fixed = signature.parameters.len()
        for kind in signature.parameter_types:
            values.append(Operand { kind: kind, value: '' })
        let position: int64 = 0
        for index in 0..node.children.len():
            let part = node.children.get(index)
            if part.kind in ['SourceEnd', 'TypeArguments'] or node.kind == 'IndexedCall' and index == node.children.len() - 1:
                continue
            if part.kind == 'SpreadExpression':
                let source = part.children.get(0)
                if source.kind == 'TupleLiteral':
                    for item in source.children:
                        if position >= fixed:
                            return Err(unsupported(part))
                        let raw = try self.expression(item)
                        let value = distributed.contains(position) ? raw : try self.convert(raw, signature.parameter_types.get(position), item)
                        values.set(position, self.hold_argument(value))
                        position += 1
                else:
                    let aggregate = self.hold_argument(try self.expression(source))
                    let parts = tuple_parts(aggregate.kind)
                    if not fixed_tuple_kind(aggregate.kind) or position + parts.len() > fixed:
                        return Err(unsupported(part))
                    for offset in 0..parts.len():
                        let selected = self.output(`extractvalue {self.layouts.llvm_type(aggregate.kind)} {aggregate.value}, {offset}`)
                        let item = Operand { kind: parts.get(offset), value: selected }
                        let value = distributed.contains(position) ? item : try self.convert(item, signature.parameter_types.get(position), part)
                        values.set(position, self.hold_argument(value))
                        position += 1
                continue
            let parameter = position
            if part.kind == 'NamedArgument':
                parameter := -1
                for index in 0..fixed:
                    if signature.parameters.get(index).value == part.value:
                        parameter := index
                        break
                if parameter < 0 or values.get(parameter).value != '':
                    return Err(unsupported(part))
            else:
                position += 1
            let expression = collection_argument(part)
            let value = try self.expression(expression)
            if parameter >= fixed:
                if not signature.c_variadic:
                    return Err(unsupported(part))
                values.append(self.hold_argument(value))
            else:
                let converted = (distributed.contains(parameter) ? value :
                    try self.convert(value, signature.parameter_types.get(parameter), expression))
                values.set(parameter, self.hold_argument(converted))
        for index in 0..fixed:
            if values.get(index).value != '':
                continue
            let parameter = signature.parameters.get(index)
            let kind = signature.parameter_types.get(index)
            let supplied = forwarded.get(parameter.value)
            if supplied is Operand:
                let value = try self.convert(supplied, kind, parameter)
                values.set(index, self.hold_argument(value))
                continue
            if forward_parameters:
                let stored = self.values.get(parameter.value)
                if stored is StorageSlot:
                    let forwarded = try self.convert(self.load_slot(stored, stored.kind), kind, parameter)
                    values.set(index, self.hold_argument(forwarded))
                    continue
            if parameter.children.len() < 2 and implicit_parent is LoweredClass:
                let fallback = try self.implicit_parent_argument(implicit_parent, parameter, receiver, kind)
                values.set(index, self.hold_argument(fallback))
                continue
            if (callee == '' and parameter.children.len() == 2 and parameter.children.get(1).kind == 'NoneLiteral'
                and option_part(kind) != ''):
                values.set(index, Operand { kind: kind, value: 'zeroinitializer' })
                continue
            if parameter.children.len() < 2 or callee == '':
                return Err(unsupported(node))
            if closure_environment != '':
                let fallback = try self.call_local_default(signature, callee, closure_environment, values, index, node)
                values.set(index, self.hold_argument(fallback))
                continue
            let prefix: list[Operand] = []
            let initializer = parameter.children.get(1)
            let label = `{callee}.default.{index}`
            # Distributed method defaults cannot depend on self or other operands.
            # Evaluate them once, even when the receiver has no elements.
            if distributed.len() != 0 or junction_kind(receiver.kind):
                if default_uses_try(initializer):
                    return Err(unsupported(initializer))
                let independent = `{label}.junction`
                let definition = DefaultExpression(independent, scope, initializer, kind)
                definition.bindings := bindings
                self.layouts.register_default(definition)
                values.set(index, self.hold_argument(self.object_invoke(independent, kind, [])))
                continue
            let default = DefaultExpression(label, scope, initializer, kind)
            default.bindings := bindings
            let effects = signature.default_effects.get(parameter.value)
            default.effectful := effects is set[string] and suspending_default(effects)
            if default.effectful and self.effect_signal == 'null':
                return Err(unsupported(initializer))
            if receiver.kind != '':
                prefix.append(receiver)
                default.add_parameter('self', receiver.kind)
            for earlier in 0..index:
                prefix.append(values.get(earlier))
                default.add_parameter(signature.parameters.get(earlier).value, signature.parameter_types.get(earlier))
            if default_uses_try(initializer):
                let eventual = task_result(signature.return_type)
                let parts = sum_parts(eventual == '' ? signature.return_type : eventual)
                if parts.len() != 2:
                    return Err(unsupported(initializer))
                default.error_kind := parts.get(1)
            self.layouts.register_default(default)
            let result = self.object_invoke(label, default.result(), prefix, effectful=default.effectful)
            if default.effectful:
                try self.check_effect_abort()
            let argument = default.error_kind == '' ? result : try self.propagate_result(result, node)
            values.set(index, self.hold_argument(try self.convert(argument, kind, initializer)))
        return Ok(values)

    fn lower_default(self, definition: DefaultExpression) -> Result[list[string], CodegenError]:
        self.substitutions := definition.bindings
        self.returns := definition.result()
        let parameters: list[string] = []
        if definition.effectful:
            self.effect_returns := true
            self.effect_handlers := '%handlers'
            self.effect_signal := '%signal'
            parameters.append('ptr %handlers')
            parameters.append('ptr %signal')
        for index in 0..definition.names.len():
            let kind = definition.types.get(index)
            let name = `%p{index}`
            parameters.append(`{self.layouts.payload_type(kind)} {name}`)
            self.bind(definition.names.get(index), Operand { kind: kind, value: name })
        let initializer = definition.expression
        let value = try self.convert(try self.expression(initializer), definition.kind, initializer)
        if definition.error_kind == '':
            try self.emit_return_value(value)
        else:
            let result = self.pack_result(self.returns, self.retain(value), true)
            try self.emit_return_value(Operand { kind: self.returns, value: result, owned: true })
        let header = `internal {self.layouts.llvm_type(self.returns)} {definition.label}({', '.join(parameters)})`
        return Ok(self.defined_function(header, self.lines))
