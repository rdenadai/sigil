    fn tuple_literal(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let parts = tuple_parts(kind)
        if parts.len() != node.children.len():
            return Err(unsupported(node))
        let contents = 'zeroinitializer'
        let ty = self.layouts.llvm_type(kind)
        let saved = self.hold_temporary(Operand { kind: kind, value: contents, owned: true })
        for index in 0..parts.len():
            let child = node.children.get(index)
            let field = parts.get(index)
            let operand = try self.expression(child)
            let value = try self.coerce(operand, field, child)
            let copied = self.snapshot(Operand { kind: field, value: value, owned: operand.owned })
            contents := self.output(`insertvalue {ty} {contents}, {self.layouts.payload_type(field)} {copied}, {index}`)
            self.lines.append(`    store {ty} {contents}, ptr {saved}`)
        let _ = self.managed_slots.pop()
        return Ok(Operand { kind: kind, value: contents, owned: true })

    fn test_tuple_pattern(self, pattern: Node, value: Operand, rejected: string,
                          names: map[string, Operand]) -> Result[None, CodegenError]:
        let fields = tuple_parts(value.kind)
        let count = pattern.children.len()
        let rest = count > 0 and pattern.children.get(count - 1).kind == 'RestPattern'
        let prefix = rest ? count - 1 : count
        if prefix > fields.len() or not rest and prefix != fields.len():
            return Err(unsupported(pattern))
        let ty = self.layouts.llvm_type(value.kind)
        for index in 0..prefix:
            let payload = self.output(`extractvalue {ty} {value.value}, {index}`)
            try self.test_pattern(pattern.children.get(index), Operand { kind: fields.get(index), value: payload }, rejected, names)
        if rest:
            let tail = pattern.children.get(prefix)
            if tail.value != '_':
                let kind = self.node_kind(tail)
                let tail_ty = self.layouts.llvm_type(kind)
                let contents = 'zeroinitializer'
                for index in prefix..fields.len():
                    let field_ty = self.layouts.payload_type(fields.get(index))
                    let payload = self.output(`extractvalue {ty} {value.value}, {index}`)
                    contents := self.output(`insertvalue {tail_ty} {contents}, {field_ty} {payload}, {index - prefix}`)
                names.set(tail.value, Operand { kind: kind, value: contents })
        return Ok(None)
