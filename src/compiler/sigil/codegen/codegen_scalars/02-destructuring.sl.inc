    fn destructured_source(self, node: Node, pattern: Option[Node]) -> Result[Operand, CodegenError]:
        if pattern is Node and pattern.kind == 'TuplePattern':
            if node.kind == 'Parenthesized':
                return self.destructured_source(node.children.get(0), pattern)
            if node.kind == 'TupleLiteral':
                return self.tuple_literal(node, self.node_kind(node), pattern)
        return self.expression(node)

    fn destructure(self, node: Node, module_scope: bool = false) -> Result[None, CodegenError]:
        let pattern = node.children.get(1)
        let source = try self.destructured_source(node.children.get(0), pattern)
        let names: map[string, Operand] = {}
        try self.test_pattern(pattern, source, '', names)
        if node.kind == 'DestructuringDeclaration' and not module_scope:
            for name, value in names:
                self.bind(name, value)
            self.release(source)
            return Ok(None)
        let destinations: list[StorageSlot] = []
        let values: list[Operand] = []
        for name, value in names:
            let storage = self.local_or_global(name)
            if storage is not StorageSlot:
                return Err(unsupported(pattern))
            let converted = try self.convert(value, storage.kind, pattern)
            destinations.append(storage)
            values.append(Operand { ...converted, value: self.retain(converted), owned: true })
        self.release(source)
        # Acquire the complete right side before releasing any old target, including during swaps.
        for index in 0..destinations.len():
            let storage = destinations.get(index)
            self.store_object_field(storage, values.get(index))
        return Ok(None)
