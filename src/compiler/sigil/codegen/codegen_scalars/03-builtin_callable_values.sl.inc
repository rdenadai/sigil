    fn bound_builtin_method_value(self, receiver: Operand, member: Node, kind: string) -> Result[Operand, CodegenError]:
        let parts = callable_parts(kind)
        if parts.len() != 2:
            return Err(unsupported(member))
        let input = parts.get(0)
        let output = parts.get(1)
        let context = qualified(qualified(receiver.kind, member.value), kind)
        let location = member.value == 'append' ? `{self.source_label}.{member.token.line}.{member.token.column}` : ''
        let name = `.sigil.builtin_method.{encoding.hex(encoding.utf8(context))}{location}`
        if self.native_declarations.get(name) is None:
            let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                         self.element_types, self.native_declarations, self.global_slots)
            if receiver.kind == 'string' and member.value == 'join':
                let result = emitter.output('call ptr @sigil_string_join(ptr %receiver, ptr %argument)')
                emitter.lines.append(`    ret ptr {result}`)
            else if list_element(receiver.kind) != '' and member.value == 'append':
                let slot = emitter.entry_slot(self.layouts.element_storage_type(input))
                emitter.store_element(slot, input, '%argument')
                let status = emitter.output(`call i8 @sigil_list_append(ptr %receiver, ptr {slot})`)
                emitter.check_status(status, member.token)
                emitter.lines.append('    ret void')
            else:
                return Err(unsupported(member))
            let inputs = `ptr %receiver, {self.layouts.payload_type(input)} %argument`
            let header = `internal {self.layouts.llvm_type(output)} @{name}({inputs})`
            self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return self.pack_bound_method(receiver, member, kind, `@{name}`)

    fn primitive_method_value(self, node: Node, primitive: string, kind: string) -> Result[Operand, CodegenError]:
        let member = node.children.get(0)
        let parts = callable_parts(kind)
        let result = parts.get(parts.len() - 1)
        let context = qualified(qualified(primitive, member.value), kind)
        let name = `.sigil.primitive_method.{encoding.hex(encoding.utf8(context))}`
        if self.native_declarations.get(name) is None:
            let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                         self.element_types, self.native_declarations, self.global_slots)
            let parameters = 'ptr %environment, ptr %handlers, ptr %signal'
            let value = Operand { kind: 'none', value: '0' }
            if member.value == 'parse':
                parameters := `{parameters}, ptr %text`
                value := try emitter.parse_primitive(Operand { kind: 'string', value: '%text' }, primitive, result, member)
            else:
                value := try emitter.primitive_static_value(node, primitive, result)
            let ty = self.layouts.llvm_type(result)
            emitter.lines.append(`    ret {ty} {value.value}`)
            let header = `internal {ty} @{name}({parameters})`
            self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(self.packed_callable(kind, `@{name}`, 'null'))
