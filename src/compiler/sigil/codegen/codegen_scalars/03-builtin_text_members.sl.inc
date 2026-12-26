    fn lower_text_member(self, receiver: Operand, member: Node, token: Token) -> Result[Operand, CodegenError]:
        let annotation = self.kinds.get(key(member.kind, member.token, member.value))
        if annotation is not Annotation:
            return Err(unsupported(member))
        if annotation.reference_module == '@provided-text':
            return self.format_text(receiver, member)
        if annotation.reference_module != '@text-member':
            return Err(unsupported(member))
        if receiver.kind == 'string':
            return self.lower_string_member(receiver, member, annotation, token)
        if receiver.kind == 'char':
            return self.lower_char_member(receiver, member.value, annotation.inferred)
        if floating(receiver.kind) and member.value == 'to_string' and member.children.len() == 1:
            let argument = collection_argument(member.children.get(0))
            let precision = try self.coerce(try self.expression(argument), 'int64', argument)
            let value = try self.coerce(receiver, 'float64', member)
            let text = self.output(`call ptr @sigil_float_fixed(double {value}, i64 {precision})`)
            self.check_text_argument(text, 'float.to_string', precision, 100, 2, token)
            return Ok(Operand { kind: 'string', value: text, owned: true })
        return Err(unsupported(member))

    fn lower_string_member(self, receiver: Operand, member: Node, annotation: Annotation, token: Token) -> Result[Operand, CodegenError]:
        let method = member.value
        if method == 'split_once':
            return Err(unsupported(member))
        let start = self.managed_slots.len()
        let source = receiver.value
        if member.children.len() > 0:
            let _ = self.hold_temporary(Operand { kind: 'string', value: self.retain(receiver), owned: true })
        let parameters = [`ptr {source}`]
        let number = '0'
        for index in 0..member.children.len():
            let child = collection_argument(member.children.get(index))
            let kind = match method:
                'join' => 'list[string]'
                'slice' or 'repeat' => 'int64'
                'pad_start' or 'pad_end' => index == 0 ? 'int64' : 'char'
                _ => 'string'
            let operand = try self.expression(child)
            let converted = try self.coerce(operand, kind, child)
            parameters.append(`{self.layouts.llvm_type(kind)} {converted}`)
            if index == 0 and kind == 'int64':
                number := converted
            if self.needs_storage(kind):
                let _ = self.hold_temporary(Operand { kind: kind, value: self.retain(operand), owned: true })
        if annotation.variant == 'slice-tail':
            parameters.append('i64 9223372036854775807')
        else if annotation.variant == 'pad-space':
            parameters.append('i32 32')
        if method in ['split', 'lines']:
            self.element_types.add('string')
            parameters.append(`ptr @{element_operations('string')}`)
        let runtime = method == 'len' ? 'scalar_length' : method
        let result_kind = annotation.inferred
        let found_index = method in ['find', 'find_last']
        let output_type = result_kind == 'bool' ? 'i8' : found_index ? 'i64' : self.layouts.llvm_type(result_kind)
        let result = self.output(`call {output_type} @sigil_string_{runtime}({', '.join(parameters)})`)
        if method in ['split', 'replace']:
            self.check_text_argument(result, `string.{method}`, '0', 0, 0, token)
        else if method in ['repeat', 'pad_start', 'pad_end']:
            self.check_text_argument(result, `string.{method}`, number, 9223372036854775807, 2, token)
        if member.children.len() == 0:
            self.release(receiver)
        self.release_temporaries(start)
        if result_kind == 'bool':
            return Ok(Operand { kind: 'bool', value: self.output(`icmp ne i8 {result}, 0`) })
        if found_index:
            let found = self.output(`icmp sge i64 {result}, 0`)
            let position = self.output(`select i1 {found}, i64 {result}, i64 0`)
            let ty = self.layouts.llvm_type(result_kind)
            let tag = self.output(`insertvalue {ty} zeroinitializer, i1 {found}, 0`)
            return Ok(Operand { kind: result_kind, value: self.output(`insertvalue {ty} {tag}, i64 {position}, 1`) })
        return Ok(Operand { kind: result_kind, value: result, owned: self.needs_storage(result_kind) })

    fn lower_char_member(self, receiver: Operand, method: string, kind: string) -> Result[Operand, CodegenError]:
        if kind == 'string':
            let text = self.output(`call ptr @sigil_char_{method}_text(i32 {receiver.value})`)
            return Ok(Operand { kind: 'string', value: text, owned: true })
        let result = self.output(`call i8 @sigil_char_{method}(i32 {receiver.value})`)
        return Ok(Operand { kind: 'bool', value: self.output(`icmp ne i8 {result}, 0`) })

    fn check_text_argument(self, value: string, name: string, argument: string, limit: int64, problem: int32, token: Token) -> None:
        let label = self.next_label()
        let invalid = self.output(`icmp eq ptr {value}, null`)
        let operation = `.argument.{name}`
        self.constants.set(operation, name)
        let place = (token.line << 32) | token.column
        self.lines.append(`    br i1 {invalid}, label %text_invalid{label}, label %text_ready{label}`)
        self.lines.append(`text_invalid{label}:`)
        self.lines.append(`    call void @sigil_runtime_error(ptr @{operation}, i64 {argument}, i64 {limit}, i32 {problem}, ptr @{self.source_label}, i64 {place})`)
        self.lines.append('    unreachable')
        self.lines.append(`text_ready{label}:`)
