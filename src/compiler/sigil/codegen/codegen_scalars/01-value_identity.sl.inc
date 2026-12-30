    fn identity(self, node: Node) -> Result[Operand, CodegenError]:
        let start = self.managed_slots.len()
        let left = try self.expression(node.children.get(0))
        if self.needs_storage(left.kind):
            let _ = self.hold_temporary(Operand { kind: left.kind, value: self.retain(left), owned: true })
        let right = try self.expression(node.children.get(1))
        let same = try self.compare_identity(node, left, right)
        self.release(right)
        self.release_temporaries(start)
        let value = node.value == 'is not' ? self.output(`xor i1 {same}, true`) : same
        return Ok(Operand { kind: 'bool', value: value })

    fn compare_identity(self, node: Node, left: Operand, right: Operand) -> Result[string, CodegenError]:
        if left.kind == 'none' or right.kind == 'none':
            let other = left.kind == 'none' ? right : left
            if option_part(other.kind) != '':
                let tag = self.output(`extractvalue {self.layouts.llvm_type(other.kind)} {other.value}, 0`)
                return Ok(self.output(`xor i1 {tag}, true`))
            return Ok(other.kind == 'none' ? 'true' : 'false')
        if self.layouts.reference_family(left.kind) == 'class' and self.layouts.reference_family(right.kind) == 'class':
            return Ok(self.output(`icmp eq ptr {left.value}, {right.value}`))
        if left.kind != right.kind:
            return Err(unsupported(node))
        if left.kind == 'string':
            let result = self.output(`call i8 @sigil_string_equals(ptr {left.value}, ptr {right.value})`)
            return Ok(self.output(`icmp ne i8 {result}, 0`))
        if floating(left.kind):
            return Ok(self.output(`fcmp oeq {self.layouts.llvm_type(left.kind)} {left.value}, {right.value}`))
        if left.kind == 'complex':
            return Ok(self.equal_complexes(left.value, right.value))
        if width(left.kind) != 0 or self.layouts.reference_family(left.kind) in ['array', 'list', 'map', 'set', 'range', 'matrix']:
            return Ok(self.output(`icmp eq {self.layouts.llvm_type(left.kind)} {left.value}, {right.value}`))
        return Err(unsupported(node))
