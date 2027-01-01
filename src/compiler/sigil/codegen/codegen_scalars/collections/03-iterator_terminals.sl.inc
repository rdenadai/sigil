    fn iterator_terminal(self, node: Node, kind: string, arguments: list[Node]) -> Result[Operand, CodegenError]:
        let reducing = node.value == 'reduce'
        let count: int64 = reducing ? 3 : 2
        if arguments.len() != count:
            return Err(unsupported(node))
        let callback_node = arguments.get(count - 1)
        let callback_kind = callback_node.kind == 'TupleCallPart' ? callback_node.value : self.node_kind(callback_node)
        let effectful = has_callable_user_effects(callback_kind)
        if effectful and self.effect_signal == 'null':
            return Err(unsupported(callback_node))
        let parts = callable_parts(callback_kind)
        if parts.len() != count:
            return Err(unsupported(callback_node))
        let element = parts.get(count - 2)
        let carried = sum_parts(kind).get(0)
        let start = self.managed_slots.len()
        let values = try self.builtin_operands(node, element)
        if values.len() != count:
            return Err(unsupported(node))
        let iterator = values.get(0)
        let accumulator = ''
        let ty = self.layouts.payload_type(carried)
        let managed = reducing and self.needs_storage(carried)
        if reducing:
            let seed = arguments.get(1)
            let initial = try self.convert(values.get(1), carried, seed)
            let retained = self.retain(initial)
            accumulator := self.entry_slot(ty)
            self.lines.append(`    store {ty} {retained}, ptr {accumulator}`)
            if managed:
                self.managed_slots.append(StorageSlot { kind: carried, address: accumulator })
        let callback = values.get(count - 1)
        let callee = self.output(`extractvalue {CALLABLE_VALUE} {callback.value}, 0`)
        let environment = self.output(`extractvalue {CALLABLE_VALUE} {callback.value}, 1`)
        let place = self.entry_slot(self.layouts.element_storage_type(element))
        let label = self.next_label()
        let pull = `terminal_pull{label}`
        let item = `terminal_item{label}`
        let empty = `terminal_empty{label}`
        let failed = `terminal_failed{label}`
        let done = `terminal_done{label}`
        self.lines.append(`    br label %{pull}`)
        self.lines.append(`{pull}:`)
        self.iterator_pull(iterator, place, item, empty, failed)
        self.lines.append(`{item}:`)
        let extracted = self.load_element(place, element)
        self.mark_unframed(self.effect_signal != 'null')
        let operands = `ptr {environment}, ptr {self.effect_handlers}, ptr {self.effect_signal}`
        let value = ''
        if reducing:
            value := self.output(`load {ty}, ptr {accumulator}`)
            operands := `{operands}, {ty} {value}`
        operands := `{operands}, {self.layouts.payload_type(element)} {extracted}`
        if carried == 'none':
            self.lines.append(`    call void {callee}({operands})`)
        else:
            let next = self.output(`call {ty} {callee}({operands})`)
            self.release(Operand { kind: carried, value: value, owned: managed })
            self.lines.append(`    store {ty} {next}, ptr {accumulator}`)
        self.release(Operand { kind: element, value: extracted, owned: true })
        if effectful:
            try self.check_effect_abort()
        self.lines.append(`    br label %{pull}`)
        self.lines.append(`{empty}:`)
        let final_value = reducing ? self.output(`load {ty}, ptr {accumulator}`) : '0'
        if managed:
            # The successful result takes the accumulator from the cleanup slot.
            self.lines.append(`    store {ty} zeroinitializer, ptr {accumulator}`)
        let success = self.pack_result(kind, final_value, success=true)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{failed}:`)
        let failure = self.pack_result(kind, self.iterator_failure(iterator), success=false)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{done}:`)
        let result = self.output(`phi {self.layouts.llvm_type(kind)} [ {success}, %{empty} ], [ {failure}, %{failed} ]`)
        self.release_temporaries(start)
        return Ok(Operand { kind: kind, value: result, owned: true })
