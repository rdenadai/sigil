    fn comptime_operand(self, node: Node, stored: ConstantValue) -> Result[Operand, CodegenError]:
        let kind = stored.kind
        if kind == 'string':
            return Ok(self.literal_text(stored.text))
        if floating(kind):
            let decimal = float_constant(stored.real.to_string())
            let value = kind == 'float32' ? self.output(`fptrunc double {decimal} to float`) : decimal
            return Ok(Operand { kind: kind, value: value })
        if kind == 'bool':
            return Ok(Operand { kind: kind, value: stored.number == 0 ? 'false' : 'true' })
        if kind == 'none' or width(kind) != 0:
            return Ok(Operand { kind: kind, value: stored.number.to_string() })
        let children: list[Node] = []
        for item in stored.items:
            let location = self.next_label().to_string()
            self.comptime_slots.set(location, item)
            children.append(Node('EmbeddedComptime', location, node.token, []))
        if kind.starts_with('list['):
            return self.list_literal(Node('ListLiteral', '', node.token, children), kind)
        if kind.starts_with('array['):
            return self.array_literal(Node('ArrayLiteral', '', node.token, children), kind)
        if kind.starts_with('tuple['):
            return self.tuple_literal(Node('TupleLiteral', '', node.token, children), kind)
        return Err(unsupported(node))
