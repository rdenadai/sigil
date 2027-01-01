    fn pack_result(self, kind: string, value: string, success: bool) -> string:
        let parts = sum_parts(kind)
        let ty = self.layouts.llvm_type(kind)
        let index: int64 = success ? 0 : 1
        let tagged = success ? self.output(`insertvalue {ty} zeroinitializer, i8 1, 0`) : 'zeroinitializer'
        return self.output(`insertvalue {ty} {tagged}, {self.layouts.payload_type(parts.get(index))} {value}, {index + 1}`)

    fn present_option(self, kind: string, operand: Operand, node: Node) -> Result[Operand, CodegenError]:
        let inner = sum_parts(kind).get(0)
        # Json erases numeric refinements while keeping the integer or real discriminator.
        let value_kind = kind == JSON_TYPE and scalar(operand.kind) ? refinement_storage(operand.kind) : operand.kind
        let payload = try self.convert(Operand { ...operand, kind: value_kind }, inner, node)
        let ty = self.layouts.llvm_type(kind)
        let tagged = self.output(`insertvalue {ty} zeroinitializer, i1 true, 0`)
        let value = self.output(`insertvalue {ty} {tagged}, {self.layouts.payload_type(inner)} {payload.value}, 1`)
        return Ok(Operand { kind: kind, value: value, owned: payload.owned })

    fn convert_option(self, operand: Operand, kind: string, node: Node) -> Result[Operand, CodegenError]:
        if operand.kind == 'none':
            return Ok(Operand { kind: kind, value: 'zeroinitializer' })
        if option_part(operand.kind) == '':
            return self.present_option(kind, operand, node)
        let source = self.layouts.llvm_type(operand.kind)
        let target = self.layouts.llvm_type(kind)
        let slot = self.entry_slot(target)
        let label = self.next_label()
        let present = self.output(`extractvalue {source} {operand.value}, 0`)
        self.lines.append(`    br i1 {present}, label %convert_some{label}, label %convert_none{label}`)
        self.lines.append(`convert_some{label}:`)
        let value = self.output(`extractvalue {source} {operand.value}, 1`)
        let inner = sum_parts(operand.kind).get(0)
        let payload = Operand { kind: inner, value: value, owned: operand.owned }
        let mapped = self.retain(try self.present_option(kind, payload, node))
        self.lines.append(`    store {target} {mapped}, ptr {slot}`)
        self.lines.append(`    br label %convert_done{label}`)
        self.lines.append(`convert_none{label}:`)
        self.lines.append(`    store {target} zeroinitializer, ptr {slot}`)
        self.lines.append(`    br label %convert_done{label}`)
        self.lines.append(`convert_done{label}:`)
        return Ok(Operand { kind: kind, value: self.output(`load {target}, ptr {slot}`), owned: true })

    fn convert_result(self, operand: Operand, target: string, node: Node) -> Result[Operand, CodegenError]:
        let source_kinds = sum_parts(operand.kind)
        let target_kinds = sum_parts(target)
        let source_type = self.layouts.llvm_type(operand.kind)
        let target_type = self.layouts.llvm_type(target)
        let storage = self.entry_slot(target_type)
        let id = self.next_label()
        let tag = self.output(`extractvalue {source_type} {operand.value}, 0`)
        let ok = self.output(`icmp ne i8 {tag}, 0`)
        let branches = [`convert_result_ok{id}`, `convert_result_error{id}`]
        let done = `convert_result_done{id}`
        self.lines.append(`    br i1 {ok}, label %{branches.get(0)}, label %{branches.get(1)}`)
        for index in 0..2:
            self.lines.append(`{branches.get(index)}:`)
            let kind = source_kinds.get(index)
            let value = self.output(`extractvalue {source_type} {operand.value}, {index + 1}`)
            let payload = Operand { kind: kind, value: value, owned: operand.owned }
            let mapped = self.retain(try self.convert(payload, target_kinds.get(index), node))
            let result = self.pack_result(target, mapped, index == 0)
            self.lines.append(`    store {target_type} {result}, ptr {storage}`)
            self.lines.append(`    br label %{done}`)
        self.lines.append(`{done}:`)
        return Ok(Operand { kind: target, value: self.output(`load {target_type}, ptr {storage}`), owned: true })

    fn result_expression(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let success = node.value == 'Ok'
        let part = sum_parts(kind).get(success ? 0 : 1)
        let operand = try self.unary_operand(node)
        let child = node.children.get(0)
        let value = self.retain(try self.convert(operand, part, child))
        return Ok(Operand { kind: kind, value: self.pack_result(kind, value, success), owned: true })

    fn try_result(self, node: Node) -> Result[Operand, CodegenError]:
        return self.propagate_result(try self.expression(node.children.get(0)), node)

    fn propagate_result(self, operand: Operand, node: Node) -> Result[Operand, CodegenError]:
        let found = sum_parts(operand.kind)
        if found.len() != 2:
            return Err(unsupported(node))
        let ty = self.layouts.llvm_type(operand.kind)
        let label = self.next_label()
        let tag = self.output(`extractvalue {ty} {operand.value}, 0`)
        let ok = self.output(`icmp ne i8 {tag}, 0`)
        self.cover_outcome('try', node, ok)
        self.lines.append(`    br i1 {ok}, label %try_ok{label}, label %try_err{label}`)
        self.lines.append(`try_err{label}:`)
        let failed = self.output(`extractvalue {ty} {operand.value}, 2`)
        let error = Operand { kind: found.get(1), value: failed, owned: operand.owned }
        try self.emit_error(error, node)
        self.lines.append(`try_ok{label}:`)
        let success = self.output(`extractvalue {ty} {operand.value}, 1`)
        return Ok(Operand { kind: found.get(0), value: success, owned: operand.owned })

    fn store_choice(self, slot: string, kind: string, operand: Operand, node: Node, join_label: string) -> Result[None, CodegenError]:
        let held = self.retain(try self.convert(operand, kind, node))
        self.lines.append(`    store {self.layouts.payload_type(kind)} {held}, ptr {slot}`)
        self.lines.append(`    br label %{join_label}`)
        return Ok(None)

    fn ternary(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let condition = try self.condition(node.children.get(0))
        let label = self.next_label()
        let slot = `%choice{label}`
        let join_label = `choice_join{label}`
        let ty = self.layouts.payload_type(kind)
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
        # Emit one branch per option. Preserve each destination type so
        # a nested fallback is converted at its own join before its parent.
        let sites: list[Node] = []
        let labels: list[string] = []
        let types: list[string] = []
        let current = node
        let target = kind
        loop current.kind == 'CoalesceExpression':
            let left = current.children.get(0)
            let option = try self.expression(left)
            let parts = sum_parts(option.kind)
            if parts.len() != 1:
                return Err(unsupported(current))
            let label = self.next_label()
            let slot = `%coalesced{label}`
            let ty = self.layouts.payload_type(target)
            let option_type = self.layouts.llvm_type(option.kind)
            self.allocations.append(`    {slot} = alloca {ty}`)
            let tag = self.output(`extractvalue {option_type} {option.value}, 0`)
            self.cover_outcome('short', current, tag, inverted=true)
            self.lines.append(`    br i1 {tag}, label %some{label}, label %none{label}`)
            self.lines.append(`some{label}:`)
            let payload = self.output(`extractvalue {option_type} {option.value}, 1`)
            let selected = Operand { kind: parts.get(0), value: payload, owned: option.owned }
            try self.store_choice(slot, target, selected, left, `coalesce_join{label}`)
            self.lines.append(`none{label}:`)
            self.release(option)
            labels.append(label)
            types.append(target)
            current := current.children.get(1)
            sites.append(current)
            if current.kind == 'CoalesceExpression':
                target := self.node_kind(current)
        let value = try self.expression(current)
        let index = sites.len()
        loop index > 0:
            index -= 1
            let label = labels.get(index)
            let slot = `%coalesced{label}`
            let join_label = `coalesce_join{label}`
            target := types.get(index)
            try self.store_choice(slot, target, value, sites.get(index), join_label)
            self.lines.append(`{join_label}:`)
            let loaded = self.output(`load {self.layouts.payload_type(target)}, ptr {slot}`)
            value := Operand { kind: target, value: loaded, owned: true }
        return Ok(value)

    fn safe_member(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let base = node.children.get(0)
        let selector = node.children.get(1)
        let start = self.managed_slots.len()
        let receiver = self.hold_argument(try self.expression(base))
        let inner = option_part(receiver.kind)
        if inner == '' or option_part(kind) == '':
            return Err(unsupported(node))
        let ty = self.layouts.llvm_type(kind)
        let storage = self.entry_slot(ty)
        let label = self.next_label()
        let join_label = `safe_join{label}`
        let option_type = self.layouts.llvm_type(receiver.kind)
        let present = self.output(`extractvalue {option_type} {receiver.value}, 0`)
        self.lines.append(`    br i1 {present}, label %safe_some{label}, label %safe_none{label}`)
        self.lines.append(`safe_some{label}:`)
        let payload = self.output(`extractvalue {option_type} {receiver.value}, 1`)
        let selected = try self.member_access(Operand { kind: inner, value: payload }, selector, node.token)
        let stored = selected.kind == 'none' ? try self.present_option(kind, selected, selector) : selected
        try self.store_choice(storage, kind, stored, selector, join_label)
        self.lines.append(`safe_none{label}:`)
        self.lines.append(`    store {ty} zeroinitializer, ptr {storage}`)
        self.lines.append(`    br label %{join_label}`)
        self.lines.append(`{join_label}:`)
        self.release_temporaries(start)
        return Ok(Operand { kind: kind, value: self.output(`load {ty}, ptr {storage}`), owned: true })
