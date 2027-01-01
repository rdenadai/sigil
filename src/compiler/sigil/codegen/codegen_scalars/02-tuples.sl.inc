    fn variadic_tuple_literal(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let start = self.managed_slots.len()
        let element = variadic_tuple_element(kind)
        let values: list[string] = []
        for part in node.children:
            let item = try self.convert(try self.expression(part), element, part)
            let snapshot = Operand { kind: element, value: self.snapshot(item), owned: self.needs_storage(element) }
            values.append(self.hold_argument(snapshot).value)
        let result = self.variadic_tuple_from_values(kind, element, values, node.token)
        self.release_temporaries(start)
        return Ok(result)

    fn convert_fixed_tuple(self, operand: Operand, target: string, node: Node) -> Result[Operand, CodegenError]:
        return self.convert_product(operand, target, tuple_parts(operand.kind), tuple_parts(target), node)

    fn convert_product(self, operand: Operand, target: string, parts: list[string], required: list[string],
                       node: Node) -> Result[Operand, CodegenError]:
        if parts.len() != required.len():
            return Err(unsupported(node))
        let source_type = self.layouts.llvm_type(operand.kind)
        let target_type = self.layouts.llvm_type(target)
        let result = 'zeroinitializer'
        for index in 0..parts.len():
            let item = self.output(`extractvalue {source_type} {operand.value}, {index}`)
            let field = required.get(index)
            let converted = try self.convert(Operand { kind: parts.get(index), value: item }, field, node)
            # Source fields are borrowed until the entire aggregate has been rebuilt.
            let value = self.retain(converted)
            result := self.output(`insertvalue {target_type} {result}, {self.layouts.payload_type(field)} {value}, {index}`)
        self.release(operand)
        return Ok(Operand { kind: target, value: result, owned: self.needs_storage(target) })

    fn widen_fixed_tuple(self, operand: Operand, target: string, node: Node) -> Result[Operand, CodegenError]:
        let start = self.managed_slots.len()
        let held = self.hold_argument(operand)
        let parts = tuple_parts(held.kind)
        let ty = self.layouts.llvm_type(held.kind)
        let element = variadic_tuple_element(target)
        let values: list[string] = []
        for index in 0..parts.len():
            let field = self.output(`extractvalue {ty} {held.value}, {index}`)
            let converted = try self.convert(Operand { kind: parts.get(index), value: field }, element, node)
            values.append(self.hold_argument(converted).value)
        let result = self.variadic_tuple_from_values(target, element, values, node.token)
        self.release_temporaries(start)
        return Ok(result)

    fn variadic_tuple_from_values(self, kind: string, element: string, values: list[string], token: Token) -> Operand:
        self.element_types.add(element)
        let ops = element_operations(element)
        let count = values.len()
        let data = 'null'
        if count > 0:
            let storage_type = `[{count} x {self.layouts.element_storage_type(element)}]`
            data := self.entry_slot(storage_type)
            for index in 0..count:
                let slot = self.output(`getelementptr inbounds {storage_type}, ptr {data}, i32 0, i64 {index}`)
                self.store_element(slot, element, values.get(index))
        let result = self.output(`call ptr @sigil_tuple_new(ptr @{ops}, ptr {data}, i64 {count})`)
        self.guard(self.output(`icmp eq ptr {result}, null`), '.out_of_memory', token)
        return Operand { kind: kind, value: result, owned: true }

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
                          names: map[string, Operand], rests: Option[list[ListRestBinding]]) -> Result[None, CodegenError]:
        let fields = tuple_parts(value.kind)
        let count = pattern.children.len()
        let prefix = tuple_pattern_prefix(pattern)
        let rest = prefix != count
        if prefix > fields.len() or not rest and prefix != fields.len():
            return Err(unsupported(pattern))
        let ty = self.layouts.llvm_type(value.kind)
        for index in 0..prefix:
            let payload = self.output(`extractvalue {ty} {value.value}, {index}`)
            try self.test_pattern(pattern.children.get(index), Operand { kind: fields.get(index), value: payload }, rejected, names, rests)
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
