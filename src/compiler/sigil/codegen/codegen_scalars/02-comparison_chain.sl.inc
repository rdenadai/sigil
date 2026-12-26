    fn compare_chain(self, node: Node) -> Result[Operand, CodegenError]:
        let operators = node.children.get(0).children
        let operands = node.children.get(1).children
        if operators.len() == 0 or operands.len() != operators.len() + 1:
            return Err(unsupported(node))
        let result = self.entry_slot('i1')
        let done = `chain_done{self.next_label()}`
        self.lines.append(`    store i1 false, ptr {result}`)
        let start = self.managed_slots.len()
        let lhs = operands.get(0)
        let left = self.hold_argument(try self.expression(lhs))
        for index in 0..operators.len():
            let rhs = operands.get(index + 1)
            let right = try self.expression(rhs)
            let comparison = try self.compare_values(operators.get(index), lhs, left, rhs, right)
            if index + 1 == operators.len():
                self.release(right)
                self.release_temporaries(start)
                self.lines.append(`    store i1 {comparison}, ptr {result}`)
                self.lines.append(`    br label %{done}`)
            else:
                # The right operand becomes the left operand of the next comparison.
                let next = Operand { ...right, value: self.retain(right), owned: self.needs_storage(right.kind) }
                self.release_temporaries(start)
                lhs := rhs
                left := self.hold_argument(next)
                let label = self.next_label()
                self.lines.append(`    br i1 {comparison}, label %chain_next{label}, label %chain_reject{label}`)
                self.lines.append(`chain_reject{label}:`)
                self.unwind(start)
                self.lines.append(`    br label %{done}`)
                self.lines.append(`chain_next{label}:`)
        self.lines.append(`{done}:`)
        return Ok(Operand { kind: 'bool', value: self.output(`load i1, ptr {result}`) })
