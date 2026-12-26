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
