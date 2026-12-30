    fn bound_builtin_method_value(self, receiver: Operand, member: Node, kind: string) -> Result[Operand, CodegenError]:
        let parts = callable_parts(kind)
        if member.value in ['equals', 'to_json', 'to_string', 'get']:
            return self.bound_value_operation(receiver, member, kind, parts)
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
            else if member.value == 'default':
                value := try emitter.default_operand(primitive, member)
            else:
                value := try emitter.primitive_static_value(node, primitive, result)
            let ty = self.layouts.llvm_type(result)
            emitter.lines.append(result == 'none' ? '    ret void' : `    ret {ty} {value.value}`)
            let header = `internal {ty} @{name}({parameters})`
            self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(self.packed_callable(kind, `@{name}`, 'null'))

    # A record or scalar receiver belongs in the closure environment itself.
    # Its native representation need not be a pointer like a class receiver.
    fn bound_value_operation(self, receiver: Operand, member: Node, kind: string,
                             parts: list[string]) -> Result[Operand, CodegenError]:
        let context = qualified(qualified(receiver.kind, member.value), kind)
        let name = `.sigil.value_operation.{encoding.hex(encoding.utf8(context))}`
        let shape = `\{ {self.layouts.payload_type(receiver.kind)} \}`
        if self.native_declarations.get(name) is None:
            let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                         self.element_types, self.native_declarations, self.global_slots)
            let held = Operand { kind: receiver.kind, value: emitter.load_element('%environment', receiver.kind) }
            let parameters = 'ptr %environment, ptr %handlers, ptr %signal'
            let result = self.layouts.llvm_type(parts.get(parts.len() - 1))
            if member.value == 'get':
                let key_kind = parts.get(0)
                let value_kind = parts.get(1)
                parameters := `{parameters}, {self.layouts.payload_type(key_kind)} %key, {self.layouts.payload_type(value_kind)} %fallback`
                let supplied = [held, Operand { kind: key_kind, value: '%key' }, Operand { kind: value_kind, value: '%fallback' }]
                let value = try emitter.hashed_operation(held, member, member.token, supplied, value_kind)
                emitter.lines.append(`    ret {result} {value.value}`)
            else if member.value == 'equals':
                parameters := `{parameters}, {self.layouts.payload_type(receiver.kind)} %other`
                let same = emitter.equal_values(receiver.kind, held.value, '%other')
                emitter.lines.append(`    ret i1 {same}`)
            else:
                let value = try (member.value == 'to_string' ? emitter.format_text(held, member) : emitter.lower_json_encoder(held, member))
                emitter.lines.append(`    ret {result} {value.value}`)
            let header = `internal {result} @{name}({parameters})`
            self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
        let environment = self.capture_environment(name, shape, [receiver])
        return Ok(self.packed_callable(kind, `@{name}`, environment))
