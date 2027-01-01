    fn primitive_static_value(self, node: Node, kind: string, result: string) -> Result[Operand, CodegenError]:
        let member = node.children.get(0)
        if member.value == 'parse':
            let argument = collection_argument(member.children.get(0))
            let input = try self.expression(argument)
            if junction_kind(result):
                return self.distribute_unary(Node('PrimitiveParse', kind, member.token, []), input, result)
            return self.parse_primitive(input, kind, result, member)
        if member.value == 'default':
            if kind == 'complex':
                return Ok(Operand { kind: kind, value: 'zeroinitializer' })
            if kind == 'string':
                return Ok(self.literal_text(''))
            return Ok(Operand { kind: kind, value: floating(kind) ? '0.0' : '0' })
        let highest = member.value == 'highest'
        let end = match kind:
            'int8' => highest ? '127' : '-128'
            'int32' => highest ? '2147483647' : '-2147483648'
            'int64' => highest ? '9223372036854775807' : '-9223372036854775808'
            'byte' => highest ? '255' : '0'
            'char' => highest ? '1114111' : '0'
            'float32' or 'float64' => highest ? '0x7FF0000000000000' : '0xFFF0000000000000'
            _ => ''
        return end == '' ? Err(unsupported(member)) : Ok(Operand { kind: kind, value: end })

    fn parse_primitive(self, text: Operand, kind: string, result: string, node: Node) -> Result[Operand, CodegenError]:
        if kind == 'string':
            return Ok(Operand { kind: result, value: self.pack_result(result, self.retain(text), true), owned: true })
        # These indices are the ABI of sigil_try_parse in the C runtime.
        let index = match kind:
            'bool' => 0
            'byte' => 1
            'int8' => 2
            'int32' => 3
            'int64' => 4
            'float32' => 5
            'float64' => 6
            'char' => 7
            'complex' => 8
            _ => -1
        if index < 0:
            return Err(unsupported(node))
        let slot = self.entry_slot(self.layouts.element_storage_type(kind))
        let error = self.entry_slot('ptr')
        self.native_declarations.set('sigil_try_parse', 'declare i8 @sigil_try_parse(ptr, i32, ptr, ptr)')
        let valid = self.output(`call i8 @sigil_try_parse(ptr {text.value}, i32 {index}, ptr {slot}, ptr {error})`)
        self.release(text)
        let label = self.next_label()
        let ty = self.layouts.llvm_type(result)
        let merged = self.entry_slot(ty)
        let success = self.output(`icmp ne i8 {valid}, 0`)
        self.lines.append(`    br i1 {success}, label %parsed{label}, label %not_parsed{label}`)
        self.lines.append(`parsed{label}:`)
        let value = self.pack_result(result, self.load_element(slot, kind), true)
        self.lines.append(`    store {ty} {value}, ptr {merged}`)
        self.lines.append(`    br label %parse_done{label}`)
        self.lines.append(`not_parsed{label}:`)
        let problem = self.pack_result(result, self.output(`load ptr, ptr {error}`), false)
        self.lines.append(`    store {ty} {problem}, ptr {merged}`)
        self.lines.append(`    br label %parse_done{label}`)
        self.lines.append(`parse_done{label}:`)
        return Ok(Operand { kind: result, value: self.output(`load {ty}, ptr {merged}`), owned: true })
