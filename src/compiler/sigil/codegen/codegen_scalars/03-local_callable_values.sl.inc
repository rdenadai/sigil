    fn install_captures(self, emitter: ScalarFunction, names: list[string], slots: list[StorageSlot], shape: string) -> None:
        for index in 0..names.len():
            let captured = slots.get(index)
            let address = emitter.output(`getelementptr inbounds {shape}, ptr %environment, i32 0, i32 {index}`)
            emitter.values.set(names.get(index), StorageSlot { kind: captured.kind, address: address })
            let declared = self.local_callables.get(captured.address)
            if declared is LocalCallable:
                emitter.local_callables.set(address, declared)

    fn bind_local_callable(self, name: string, value: Operand, declaration: LocalCallable) -> None:
        self.bind(name, value)
        let slot = self.values.get(name)
        if slot is StorageSlot:
            self.local_callables.set(slot.address, declaration)

    fn declare_local_callable(self, node: Node) -> Result[None, CodegenError]:
        let kind = self.node_kind(node)
        let parts = callable_parts(kind)
        if parts.len() == 0:
            return Err(unsupported(node))
        let parameters: list[Node] = []
        let body = node.children
        if node.children.len() > 0 and node.children.get(0).kind == 'Parameters':
            let header = node.children.get(0)
            if header.value.contains('async') or node.children.get(3).children.len() != 0 or node.children.get(4).value != '':
                return Err(unsupported(node))
            parameters := header.children
            body := node.children.get(2).children
        if parts.len() != parameters.len() + 1:
            return Err(unsupported(node))
        let declaration = self.kinds.get(key(node.kind, node.token, node.value))
        let binding = declaration is Annotation ? declaration.binding_index : -1
        let excluded: set[string] = {node.value}
        let captures: set[string] = {}
        let parameter_types: list[string] = []
        for index in 0..parameters.len():
            let parameter = parameters.get(index)
            if parameter.children.len() > 1:
                self.collect_lambda_captures(parameter.children.get(1), excluded, captures, binding)
            excluded.add(parameter.value)
            parameter_types.append(parts.get(index))
        for statement in body:
            self.collect_lambda_captures(statement, excluded, captures, binding)
        let names: list[string] = []
        for name in captures:
            names.append(name)
        names.sort()
        let types: list[string] = []
        let slots: list[StorageSlot] = []
        let values: list[Operand] = []
        for name in names:
            let captured = self.values.get(name)
            if captured is not StorageSlot:
                return Err(unsupported(node))
            slots.append(captured)
            values.append(self.load_slot(captured, captured.kind))
            types.append(self.layouts.payload_type(captured.kind))
        let shape = `\{ {', '.join(types)} \}`
        let bindings = self.substitutions.keys()
        bindings.sort()
        let specialization: list[string] = []
        for parameter in bindings:
            specialization.append(self.substitutions.get(parameter, ''))
        let context = ','.join([kind, shape, ','.join(specialization)])
        let name = `.sigil.local{self.source_label}.{node.token.line}.{node.token.column}.{encoding.hex(encoding.utf8(context))}`
        let signature = Signature(node.value, node.token, parameters, parameter_types, parts.get(parts.len() - 1), body, GenericParameters())
        let declared = LocalCallable(signature, `@{name}`)
        if self.native_declarations.get(name) is None:
            try self.define_local_callable(declared, kind, shape, names, slots)
        let environment = self.capture_environment(name, shape, values)
        self.bind_local_callable(node.value, self.packed_callable(kind, declared.label, environment), declared)
        return Ok(None)

    fn local_callable_emitter(self, declared: LocalCallable, kind: string, shape: string, names: list[string],
                              slots: list[StorageSlot]) -> ScalarFunction:
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        emitter.substitutions := self.substitutions
        self.install_captures(emitter, names, slots, shape)
        # The caller keeps the environment alive throughout the body.
        let recursive = emitter.packed_callable(kind, declared.label, '%environment')
        let slot = emitter.entry_slot(CALLABLE_VALUE)
        emitter.lines.append(`    store {CALLABLE_VALUE} {recursive.value}, ptr {slot}`)
        emitter.values.set(declared.signature.name, StorageSlot { kind: kind, address: slot })
        emitter.local_callables.set(slot, declared)
        return emitter

    fn local_parameters(self, signature: Signature, count: int64, with_context: bool = false) -> list[string]:
        let arguments = ['ptr %environment']
        if with_context:
            arguments.append('ptr %handlers')
            arguments.append('ptr %signal')
        for index in 0..count:
            let kind = signature.parameter_types.get(index)
            let value = `%arg{index}`
            arguments.append(`{self.layouts.payload_type(kind)} {value}`)
            self.bind(signature.parameters.get(index).value, Operand { kind: kind, value: value })
        return arguments

    fn define_local_callable(self, declared: LocalCallable, kind: string, shape: string, names: list[string],
                             slots: list[StorageSlot]) -> Result[None, CodegenError]:
        let signature = declared.signature
        let emitter = self.local_callable_emitter(declared, kind, shape, names, slots)
        emitter.returns := signature.return_type
        let arguments = emitter.local_parameters(signature, signature.parameters.len(), with_context=true)
        if not (try emitter.block(signature.body, scoped=false)):
            if emitter.returns == 'none':
                try emitter.emit_return_value(Operand { kind: 'none', value: '0' })
            else:
                emitter.lines.append('    unreachable')
        let header = `internal {self.layouts.llvm_type(emitter.returns)} {declared.label}({', '.join(arguments)})`
        self.native_declarations.set(declared.label.slice(1, declared.label.len()), '\n'.join(emitter.defined_function(header, emitter.lines)))
        for index in 0..signature.parameters.len():
            let parameter = signature.parameters.get(index)
            if parameter.children.len() < 2:
                continue
            let initializer = parameter.children.get(1)
            let default_emitter = self.local_callable_emitter(declared, kind, shape, names, slots)
            let inputs = default_emitter.local_parameters(signature, index)
            let expected = signature.parameter_types.get(index)
            let returned = try self.local_default_result(signature, initializer, expected)
            default_emitter.returns := returned
            let value = try default_emitter.convert(try default_emitter.expression(initializer), expected, initializer)
            if returned == expected:
                try default_emitter.emit_return_value(value)
            else:
                let result = default_emitter.pack_result(returned, default_emitter.retain(value), true)
                try default_emitter.emit_return_value(Operand { kind: returned, value: result, owned: true })
            let name = `{declared.label}.default.{index}`
            let header = `internal {self.layouts.llvm_type(returned)} {name}({', '.join(inputs)})`
            self.native_declarations.set(name, '\n'.join(default_emitter.defined_function(header, default_emitter.lines)))
        return Ok(None)

    fn local_default_result(self, signature: Signature, initializer: Node, expected: string) -> Result[string, CodegenError]:
        if not default_uses_try(initializer):
            return Ok(expected)
        let parts = sum_parts(signature.return_type)
        if parts.len() != 2:
            return Err(unsupported(initializer))
        return Ok(`Result[{expected}, {parts.get(1)}]`)

    fn call_local_default(self, signature: Signature, callee: string, environment: string, values: list[Operand],
                          index: int64, node: Node) -> Result[Operand, CodegenError]:
        let arguments = [`ptr {environment}`]
        for earlier in 0..index:
            let value = values.get(earlier)
            arguments.append(`{self.layouts.payload_type(value.kind)} {value.value}`)
        let expected = signature.parameter_types.get(index)
        let initializer = signature.parameters.get(index).children.get(1)
        let returned = try self.local_default_result(signature, initializer, expected)
        let value = self.output(`call {self.layouts.llvm_type(returned)} {callee}.default.{index}({', '.join(arguments)})`)
        let result = Operand { kind: returned, value: value, owned: self.needs_storage(returned) }
        return returned == expected ? Ok(result) : self.propagate_result(result, node)
