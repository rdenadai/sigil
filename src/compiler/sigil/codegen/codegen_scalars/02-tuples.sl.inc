    fn tuple_literal(self, node: Node, kind: string, direct: Option[Node] = None) -> Result[Operand, CodegenError]:
        let parts = tuple_parts(kind)
        if parts.len() != node.children.len():
            return Err(unsupported(node))
        let contents = 'zeroinitializer'
        let ty = self.layouts.llvm_type(kind)
        let saved = self.hold_temporary(Operand { kind: kind, value: contents, owned: true })
        let prefix = direct is Node ? tuple_pattern_prefix(direct) : 0
        for index in 0..parts.len():
            let child = node.children.get(index)
            let field = parts.get(index)
            let pattern = direct is Node and index < prefix ? direct.children.get(index) : None
            let operand = try self.destructured_source(child, pattern)
            let converted = try self.convert(operand, field, child)
            let copied = pattern is Node ? self.retain(converted) : self.snapshot(converted)
            contents := self.output(`insertvalue {ty} {contents}, {self.layouts.payload_type(field)} {copied}, {index}`)
            self.lines.append(`    store {ty} {contents}, ptr {saved}`)
        let _ = self.managed_slots.pop()
        return Ok(Operand { kind: kind, value: contents, owned: true })

    fn test_tuple_pattern(self, pattern: Node, value: Operand, rejected: string,
                          names: map[string, Operand]) -> Result[None, CodegenError]:
        let fields = tuple_parts(value.kind)
        let count = pattern.children.len()
        let prefix = tuple_pattern_prefix(pattern)
        let rest = prefix != count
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
