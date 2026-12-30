    fn integer_power(self, token: Token, kind: string, base: string, exponent: string) -> string:
        let ty = self.layouts.llvm_type(kind)
        self.guard(self.output(`icmp slt {ty} {exponent}, 0`), '.negative_exponent', token)
        let factor_slot = self.entry_slot(ty)
        let exponent_slot = self.entry_slot(ty)
        let product_slot = self.entry_slot(ty)
        self.lines.append(`    store {ty} {base}, ptr {factor_slot}`)
        self.lines.append(`    store {ty} {exponent}, ptr {exponent_slot}`)
        self.lines.append(`    store {ty} 1, ptr {product_slot}`)
        let label = self.next_label()
        self.lines.append(`    br label %power_loop{label}`)
        self.lines.append(`power_loop{label}:`)
        let remaining = self.output(`load {ty}, ptr {exponent_slot}`)
        let done = self.output(`icmp eq {ty} {remaining}, 0`)
        self.lines.append(`    br i1 {done}, label %power_done{label}, label %power_bit{label}`)
        self.lines.append(`power_bit{label}:`)
        let factor = self.output(`load {ty}, ptr {factor_slot}`)
        let low = self.output(`and {ty} {remaining}, 1`)
        let odd = self.output(`icmp ne {ty} {low}, 0`)
        self.lines.append(`    br i1 {odd}, label %power_product{label}, label %power_next{label}`)
        self.lines.append(`power_product{label}:`)
        let product = self.output(`load {ty}, ptr {product_slot}`)
        let multiplied = self.checked('smul', kind, product, factor, token)
        self.lines.append(`    store {ty} {multiplied}, ptr {product_slot}`)
        self.lines.append(`    br label %power_next{label}`)
        self.lines.append(`power_next{label}:`)
        let next = self.output(`lshr {ty} {remaining}, 1`)
        let last = self.output(`icmp eq {ty} {next}, 0`)
        # The final multiplication does not need another square, which could overflow.
        self.lines.append(`    br i1 {last}, label %power_done{label}, label %power_square{label}`)
        self.lines.append(`power_square{label}:`)
        let squared = self.checked('smul', kind, factor, factor, token)
        self.lines.append(`    store {ty} {squared}, ptr {factor_slot}`)
        self.lines.append(`    store {ty} {next}, ptr {exponent_slot}`)
        self.lines.append(`    br label %power_loop{label}`)
        self.lines.append(`power_done{label}:`)
        return self.output(`load {ty}, ptr {product_slot}`)

    fn byte_update(self, node: Node, operator: string, before: string, operand: Operand) -> Result[Operand, CodegenError]:
        # Byte operations use promoted operands. Check wide shift counts before
        # narrowing, and check the result before writing back to the byte slot.
        let shift = operator in ['<<', '>>']
        let kind = operand.kind == 'int64' and not shift ? 'int64' : 'int32'
        let ty = self.layouts.llvm_type(kind)
        let left = self.output(`zext i8 {before} to {ty}`)
        let right = ''
        if shift and operand.kind == 'int64':
            self.guard(self.output(`icmp uge i64 {operand.value}, 32`), '.invalid_shift', node.token)
            right := self.output(`trunc i64 {operand.value} to i32`)
        else:
            right := try self.coerce(operand, kind, node.children.get(1))
        let result = try self.integer_binary(node, kind, operator, left, right)
        self.guard(self.output(`icmp ugt {ty} {result.value}, 255`), '.integer_overflow', node.token)
        return Ok(Operand { kind: 'byte', value: self.output(`trunc {ty} {result.value} to i8`) })

    fn mixed_integer_update(self, node: Node, operator: string, lhs: Operand, rhs: Operand) -> Result[Operand, CodegenError]:
        let wide = lhs.kind == 'int64' or rhs.kind == 'int64' ? 'int64' : 'int32'
        let left = try self.coerce(lhs, wide, node.children.get(0))
        let right = try self.coerce(rhs, wide, node.children.get(1))
        let computed = try self.integer_binary(node, wide, operator, left, right)
        let updated = computed.value
        if wide == lhs.kind:
            return Ok(Operand { kind: wide, value: updated })
        let wide_type = self.layouts.llvm_type(wide)
        let narrow_type = self.layouts.llvm_type(lhs.kind)
        let narrowed = self.output(`trunc {wide_type} {updated} to {narrow_type}`)
        let extension = lhs.kind == 'byte' ? 'zext' : 'sext'
        let restored = self.output(`{extension} {narrow_type} {narrowed} to {wide_type}`)
        self.guard(self.output(`icmp ne {wide_type} {restored}, {updated}`), '.integer_overflow', node.token)
        return Ok(Operand { kind: lhs.kind, value: narrowed })
