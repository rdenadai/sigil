    fn default_array(self, kind: string, node: Node) -> Result[Operand, CodegenError]:
        let parts = array_parts(kind)
        let length = integer_literal(parts.get(1, '')) ?? -1
        if length < 0:
            return Err(unsupported(node))
        let element = parts.get(0)
        self.element_types.add(element)
        let ops = element_operations(element)
        let pointer = self.output(`call ptr @sigil_array_new_unset(ptr @{ops}, i64 {length})`)
        if length != 0:
            let slot = self.entry_slot(self.layouts.element_storage_type(element))
            let label = self.next_label()
            self.lines.append(`    br label %array_default_start{label}`)
            self.lines.append(`array_default_start{label}:`)
            self.lines.append(`    br label %array_default_item{label}`)
            self.lines.append(`array_default_item{label}:`)
            let next = `%array_default_next{label}`
            let index = self.output(`phi i64 [ 0, %array_default_start{label} ], [ {next}, %array_default_advance{label} ]`)
            let value = try self.default_operand(element, node)
            self.store_element(slot, element, value.value)
            self.lines.append(`    call void @sigil_array_put(ptr {pointer}, i64 {index}, ptr {slot})`)
            self.release(value)
            self.lines.append(`    br label %array_default_advance{label}`)
            self.lines.append(`array_default_advance{label}:`)
            self.lines.append(`    {next} = add i64 {index}, 1`)
            let finished = self.output(`icmp eq i64 {next}, {length}`)
            self.lines.append(`    br i1 {finished}, label %array_default_done{label}, label %array_default_item{label}`)
            self.lines.append(`array_default_done{label}:`)
        return Ok(Operand { kind: kind, value: pointer, owned: true })

    fn array_literal(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let parts = array_parts(kind)
        let count = node.children.len()
        if parts.len() != 2 or (integer_literal(parts.get(1)) ?? -1) != count:
            return Err(unsupported(node))
        let element = parts.get(0)
        self.element_types.add(element)
        let ops = element_operations(element)
        let data = 'null'
        let start = self.managed_slots.len()
        if count != 0:
            let storage = `[{count} x {self.layouts.element_storage_type(element)}]`
            data := self.entry_slot(storage)
            for index in 0..count:
                let child = node.children.get(index)
                let value = try self.convert(try self.expression(child), element, child)
                let slot = self.output(`getelementptr inbounds {storage}, ptr {data}, i64 0, i64 {index}`)
                self.store_element(slot, element, self.retain(value))
                if self.needs_storage(element):
                    self.managed_slots.append(StorageSlot { kind: element, address: slot })
        let pointer = self.output(`call ptr @sigil_array_new(ptr @{ops}, ptr {data}, i64 {count})`)
        self.release_temporaries(start)
        self.guard(self.output(`icmp eq ptr {pointer}, null`), '.out_of_memory', node.token)
        return Ok(Operand { kind: kind, value: pointer, owned: true })

    fn read_array_element(self, receiver: Operand, index: string, element: string) -> Operand:
        let data = self.output(`call ptr @sigil_array_data(ptr {receiver.value})`)
        let ty = self.layouts.element_storage_type(element)
        let slot = self.output(`getelementptr inbounds {ty}, ptr {data}, i64 {index}`)
        return Operand { kind: element, value: self.load_element(slot, element) }
