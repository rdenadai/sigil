    fn pack_result(self, kind: string, value: string, success: bool) -> string:
        let parts = sum_parts(kind)
        let ty = self.layouts.llvm_type(kind)
        let index: int64 = success ? 0 : 1
        let tagged = success ? self.output(`insertvalue {ty} zeroinitializer, i8 1, 0`) : 'zeroinitializer'
        return self.output(`insertvalue {ty} {tagged}, {self.layouts.payload_type(parts.get(index))} {value}, {index + 1}`)

    fn result_expression(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        if node.children.len() != 1:
            return Err(unsupported(node))
        let success = node.value == 'Ok'
        let part = sum_parts(kind).get(success ? 0 : 1)
        let child = node.children.get(0)
        let operand = try self.expression(child)
        let stored = try self.coerce(operand, part, child)
        let value = self.retain(Operand { kind: part, value: stored, owned: operand.owned })
        return Ok(Operand { kind: kind, value: self.pack_result(kind, value, success), owned: true })

    fn try_result(self, node: Node) -> Result[Operand, CodegenError]:
        let child = node.children.get(0)
        let operand = try self.expression(child)
        let found = sum_parts(operand.kind)
        let wanted = sum_parts(self.returns)
        if found.len() != 2 or wanted.len() != 2 or found.get(1) != wanted.get(1) or self.entry:
            return Err(unsupported(node))
        let ty = self.layouts.llvm_type(operand.kind)
        let label = self.next_label()
        let tag = self.output(`extractvalue {ty} {operand.value}, 0`)
        let ok = self.output(`icmp ne i8 {tag}, 0`)
        self.lines.append(`    br i1 {ok}, label %try_ok{label}, label %try_err{label}`)
        self.lines.append(`try_err{label}:`)
        let failed = self.output(`extractvalue {ty} {operand.value}, 2`)
        let error = self.retain(Operand { kind: found.get(1), value: failed, owned: operand.owned })
        let returned = self.pack_result(self.returns, error, success=false)
        self.unwind(0)
        self.lines.append(`    ret {self.layouts.llvm_type(self.returns)} {returned}`)
        self.lines.append(`try_ok{label}:`)
        let success = self.output(`extractvalue {ty} {operand.value}, 1`)
        return Ok(Operand { kind: found.get(0), value: success, owned: operand.owned })

    fn store_choice(self, slot: string, kind: string, operand: Operand, node: Node, join_label: string) -> Result[None, CodegenError]:
        let converted = try self.coerce(operand, kind, node)
        let held = self.retain(Operand { kind: kind, value: converted, owned: operand.owned })
        self.lines.append(`    store {self.layouts.llvm_type(kind)} {held}, ptr {slot}`)
        self.lines.append(`    br label %{join_label}`)
        return Ok(None)

    fn ternary(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let condition = try self.condition(node.children.get(0))
        let label = self.next_label()
        let slot = `%choice{label}`
        let join_label = `choice_join{label}`
        let ty = self.layouts.llvm_type(kind)
        self.allocations.append(`    {slot} = alloca {ty}`)
        self.lines.append(`    br i1 {condition}, label %choice_yes{label}, label %choice_no{label}`)
        self.lines.append(`choice_yes{label}:`)
        let yes = node.children.get(1)
        try self.store_choice(slot, kind, try self.expression(yes), yes, join_label)
        self.lines.append(`choice_no{label}:`)
        let no = node.children.get(2)
        try self.store_choice(slot, kind, try self.expression(no), no, join_label)
        self.lines.append(`{join_label}:`)
        return Ok(Operand { kind: kind, value: self.output(`load {ty}, ptr {slot}`), owned: true })

    fn coalesce(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let left = node.children.get(0)
        let right = node.children.get(1)
        let option = try self.expression(left)
        let parts = sum_parts(option.kind)
        if parts.len() != 1:
            return Err(unsupported(node))
        let label = self.next_label()
        let slot = `%coalesced{label}`
        let join_label = `coalesce_join{label}`
        let ty = self.layouts.llvm_type(kind)
        let option_type = self.layouts.llvm_type(option.kind)
        self.allocations.append(`    {slot} = alloca {ty}`)
        let tag = self.output(`extractvalue {option_type} {option.value}, 0`)
        self.lines.append(`    br i1 {tag}, label %some{label}, label %none{label}`)
        self.lines.append(`some{label}:`)
        let payload = self.output(`extractvalue {option_type} {option.value}, 1`)
        try self.store_choice(slot, kind, Operand { kind: parts.get(0), value: payload, owned: option.owned }, left, join_label)
        self.lines.append(`none{label}:`)
        self.release(option)
        try self.store_choice(slot, kind, try self.expression(right), right, join_label)
        self.lines.append(`{join_label}:`)
        return Ok(Operand { kind: kind, value: self.output(`load {ty}, ptr {slot}`), owned: true })
