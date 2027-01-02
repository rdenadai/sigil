    fn destructured_source(self, node: Node, pattern: Option[Node]) -> Result[Operand, CodegenError]:
        if pattern is Node and pattern.kind == 'TuplePattern':
            if node.kind == 'Parenthesized':
                return self.destructured_source(node.children.get(0), pattern)
            if node.kind == 'TupleLiteral':
                return self.tuple_literal(node, self.node_kind(node), pattern)
        return self.expression(node)

    fn destructure(self, node: Node, module_scope: bool = false) -> Result[None, CodegenError]:
        let pattern = node.children.get(1)
        let source = try self.destructured_source(node.children.get(0), direct_tuple_plan(node.children.get(0), [pattern]))
        let names: map[string, Operand] = {}
        let projections: list[Operand] = []
        if pattern.kind == 'TuplePattern' and variadic_tuple_element(source.kind) != '':
            try self.destructure_variadic_tuple(pattern, source, names, projections)
        else:
            let rests: list[ListRestBinding] = []
            # The names borrow from the source, which is released below.
            try self.test_pattern(pattern, Operand { ...source, owned: false }, '', names, rests)
            for binding in rests:
                let copy = self.copy_pattern_tail(binding)
                projections.append(copy)
                names.set(binding.pattern.value, Operand { ...copy, owned: false })
        if node.kind == 'DestructuringDeclaration' and not module_scope:
            for name, value in names:
                self.bind(name, value)
            for projection in projections:
                self.release(projection)
            self.release(source)
            return Ok(None)
        let destinations: list[StorageSlot] = []
        let values: list[Operand] = []
        for name, value in names:
            let storage = self.local_or_global(name)
            if storage is None:
                storage := self.imported_destination(pattern, name)
            if storage is not StorageSlot:
                return Err(unsupported(pattern))
            let converted = try self.convert(value, storage.kind, pattern)
            destinations.append(storage)
            values.append(Operand { ...converted, value: self.retain(converted), owned: true })
        for projection in projections:
            self.release(projection)
        self.release(source)
        # Acquire the complete right side before releasing any old target, including during swaps.
        for index in 0..destinations.len():
            let storage = destinations.get(index)
            self.store_object_field(storage, values.get(index))
        return Ok(None)

    fn imported_destination(self, pattern: Node, name: string) -> Option[StorageSlot]:
        if pattern.value == name and pattern.kind in ['IdentifierPattern', 'ShorthandPattern', 'RestPattern']:
            return self.referenced_global(pattern)
        for child in pattern.children:
            let slot = self.imported_destination(child, name)
            if slot is StorageSlot:
                return slot
        return None

    fn destructure_variadic_tuple(self, pattern: Node, source: Operand, names: map[string, Operand],
                                 projections: list[Operand]) -> Result[None, CodegenError]:
        let prefix = tuple_pattern_prefix(pattern)
        if prefix == pattern.children.len() or prefix > 1:
            return Err(unsupported(pattern))
        let rest = pattern.children.get(prefix)
        if prefix == 0:
            if rest.value != '_':
                names.set(rest.value, Operand { ...source, owned: false })
            return Ok(None)
        let head = pattern.children.get(0)
        if head.kind != 'WildcardPattern':
            let element = variadic_tuple_element(source.kind)
            let slot = self.entry_slot(self.layouts.element_storage_type(element))
            let status = self.output(`call i8 @sigil_tuple_get(ptr {source.value}, i64 0, ptr {slot})`)
            self.check_status(status, head.token)
            let part = Operand { kind: element, value: self.load_element(slot, element), owned: self.needs_storage(element) }
            projections.append(part)
            try self.test_pattern(head, Operand { ...part, owned: false }, '', names)
        if rest.value != '_':
            let tail = self.variadic_tail(source)
            projections.append(tail)
            names.set(rest.value, Operand { ...tail, owned: false })
        return Ok(None)

    fn variadic_tail(self, source: Operand) -> Operand:
        let tail = self.output(`call ptr @sigil_tuple_tail(ptr {source.value})`)
        let kind = `Option[{source.kind}]`
        let ty = self.layouts.llvm_type(kind)
        let present = self.output(`icmp ne ptr {tail}, null`)
        let tagged = self.output(`insertvalue {ty} zeroinitializer, i1 {present}, 0`)
        let value = self.output(`insertvalue {ty} {tagged}, ptr {tail}, 1`)
        return Operand { kind: kind, value: value, owned: true }
