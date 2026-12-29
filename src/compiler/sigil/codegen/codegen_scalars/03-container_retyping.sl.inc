    fn retype_container(self, operand: Operand, target: string, family: string, node: Node) -> Result[Operand, CodegenError]:
        if family == 'iterator':
            return self.retype_iterator(operand, target, node)
        let callee = `sigil_{family}_retype_preserving`
        if family == 'map':
            let source = map_parts(operand.kind)
            let kinds = map_parts(target)
            let key_kind = kinds.get(0)
            let value_kind = kinds.get(1)
            self.element_types.add(key_kind)
            self.element_types.add(value_kind)
            let key_ops = element_operations(key_kind)
            let value_ops = element_operations(value_kind)
            let key_callback = try self.retype_callback(source.get(0), key_kind, node)
            let value_callback = try self.retype_callback(source.get(1), value_kind, node)
            self.native_declarations.set(callee, `declare ptr @{callee}(ptr, ptr, ptr, ptr, ptr)`)
            let value = self.output(`call ptr @{callee}(ptr {operand.value}, ptr @{key_ops}, ptr @{value_ops}, ptr {key_callback}, ptr {value_callback})`)
            self.release(operand)
            return Ok(Operand { kind: target, value: value, owned: true })
        let before = list_element(operand.kind)
        let after = list_element(target)
        if family == 'array':
            let source = array_parts(operand.kind)
            let kinds = array_parts(target)
            if source.get(1) != kinds.get(1):
                return Err(unsupported(node))
            before := source.get(0)
            after := kinds.get(0)
        else if family == 'tuple':
            before := variadic_tuple_element(operand.kind)
            after := variadic_tuple_element(target)
        else if family == 'set':
            before := set_element(operand.kind)
            after := set_element(target)
        let callback = try self.retype_callback(before, after, node)
        self.element_types.add(after)
        self.native_declarations.set(callee, `declare ptr @{callee}(ptr, ptr, ptr)`)
        let value = self.output(`call ptr @{callee}(ptr {operand.value}, ptr @{element_operations(after)}, ptr {callback})`)
        self.release(operand)
        return Ok(Operand { kind: target, value: value, owned: true })

    fn retype_iterator(self, operand: Operand, target: string, node: Node) -> Result[Operand, CodegenError]:
        let before = iterator_element(operand.kind)
        let after = iterator_element(target)
        let callback = try self.retype_callback(before, after, node)
        let trampoline = `.sigil.retype.iterator.{encoding.hex(encoding.utf8(qualified(before, after)))}`
        if self.native_declarations.get(trampoline) is None:
            let definition = [
                `define internal i8 @{trampoline}(ptr %function, ptr %environment, ptr %input, ptr %output) \{`,
                'entry:',
                `    call void {callback}(ptr %input, ptr %output)`,
                '    ret i8 1',
                '}',
            ]
            self.native_declarations.set(trampoline, '\n'.join(definition))
        self.element_types.add(before)
        self.element_types.add(after)
        self.native_declarations.set('sigil_transform_iterator_new', 'declare ptr @sigil_transform_iterator_new(ptr, ptr, ptr, ptr, ptr, ptr)')
        let input_ops = element_operations(before)
        let output_ops = element_operations(after)
        let value = self.output(`call ptr @sigil_transform_iterator_new(ptr {operand.value}, ptr @{input_ops}, ptr @{output_ops}, ptr @{trampoline}, ptr null, ptr null)`)
        self.release(operand)
        return Ok(Operand { kind: target, value: value, owned: true })

    fn retype_callback(self, source: string, target: string, node: Node) -> Result[string, CodegenError]:
        if source == target:
            return Ok('null')
        if ((source != 'none' and not self.layouts.available(source)) or
            (target != 'none' and not self.layouts.available(target))):
            return Err(unsupported(node))
        let name = `.sigil.retype.{encoding.hex(encoding.utf8(qualified(source, target)))}`
        if self.native_declarations.get(name) is None:
            let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                         self.element_types, self.native_declarations, self.global_slots)
            let input = Operand { kind: source, value: emitter.load_element('%input', source) }
            let converted = try emitter.convert(input, target, node)
            emitter.store_element('%output', target, emitter.retain(converted))
            emitter.lines.append('    ret void')
            let header = `internal void @{name}(ptr %input, ptr %output)`
            self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(`@{name}`)
