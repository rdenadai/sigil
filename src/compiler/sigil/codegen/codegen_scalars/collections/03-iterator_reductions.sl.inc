    # sum, some, every, and min and max of one argument: one loop over the iterator of the source, which stops at the
    # first item that decides `some` or `every`.
    fn reduction(self, node: Node, info: Annotation) -> Result[Operand, CodegenError]:
        let element = self.resolve_kind(info.variant)
        let kind = self.node_kind(node)
        let fallible = kind.starts_with('Result[')
        let value_kind = fallible ? sum_parts(kind).get(0) : kind
        let name = node.value
        let tests = name in ['some', 'every']
        if element == '' or not self.layouts.available(element):
            return Err(unsupported(node))
        self.element_types.add(element)
        let start = self.managed_slots.len()
        let values = try self.builtin_operands(node, element)
        if values.len() < 1 or values.len() > 2:
            return Err(unsupported(node))
        let iterator = values.get(0)
        # The value so far: the sum, the best item, or nothing for `some` and `every`, which know theirs on leaving.
        let item_kind = name == 'min' or name == 'max' ? refinement_storage(element) : value_kind
        let held_kind = name == 'min' or name == 'max' ? item_kind : value_kind
        let ty = self.layouts.payload_type(held_kind)
        let accumulator = self.entry_slot(ty)
        let present = ''
        let initial = name == 'sum' and floating(value_kind) ? '0.000000e+00' : 'zeroinitializer'
        if name == 'sum' and not floating(value_kind):
            initial := '0'
        self.lines.append(`    store {ty} {initial}, ptr {accumulator}`)
        let managed = not tests and name != 'sum' and self.needs_storage(held_kind)
        if managed:
            self.managed_slots.append(StorageSlot { kind: held_kind, address: accumulator })
        if name == 'min' or name == 'max':
            present := self.entry_slot('i1')
            self.lines.append(`    store i1 false, ptr {present}`)
        let result_type = self.layouts.llvm_type(kind)
        let result_slot = self.entry_slot(result_type)
        let place = self.entry_slot(self.layouts.element_storage_type(element))
        let label = self.next_label()
        let pull = `reduction_pull{label}`
        let item = `reduction_item{label}`
        let empty = `reduction_empty{label}`
        let failed = `reduction_failed{label}`
        let decided = `reduction_decided{label}`
        let done = `reduction_done{label}`
        self.lines.append(`    br label %{pull}`)
        self.lines.append(`{pull}:`)
        self.iterator_pull(iterator, place, item, empty, failed)
        self.lines.append(`{item}:`)
        let extracted = self.load_element(place, element)
        let next = Operand { kind: element, value: extracted, owned: true }
        if tests:
            let hit = extracted
            if values.len() == 2:
                let callback = values.get(1)
                let target = self.output(`extractvalue {CALLABLE_VALUE} {callback.value}, 0`)
                let environment = self.output(`extractvalue {CALLABLE_VALUE} {callback.value}, 1`)
                hit := self.output(`call i1 {target}(ptr {environment}, ptr null, ptr null, {self.layouts.payload_type(element)} {extracted})`)
            self.release(next)
            let yes = name == 'some' ? decided : pull
            let no = name == 'some' ? pull : decided
            self.lines.append(`    br i1 {hit}, label %{yes}, label %{no}`)
        else if name == 'sum':
            let total = self.output(`load {ty}, ptr {accumulator}`)
            let converted = try self.coerce(Operand { ...next, owned: false }, value_kind, node)
            let added = floating(value_kind) ? try self.float_binary(node, value_kind, '+', total, converted) :
                        try self.integer_binary(node, value_kind, '+', total, converted)
            self.lines.append(`    store {ty} {added.value}, ptr {accumulator}`)
            self.lines.append(`    br label %{pull}`)
        else:
            let first = `reduction_first{label}`
            let compare = `reduction_compare{label}`
            let kept = `reduction_kept{label}`
            let seen = self.output(`load i1, ptr {present}`)
            self.lines.append(`    br i1 {seen}, label %{compare}, label %{first}`)
            self.lines.append(`{first}:`)
            let candidate = Operand { kind: item_kind, value: extracted }
            let owned = self.retain(candidate)
            self.lines.append(`    store {ty} {owned}, ptr {accumulator}`)
            self.lines.append(`    store i1 true, ptr {present}`)
            self.lines.append(`    br label %{kept}`)
            self.lines.append(`{compare}:`)
            let best = self.output(`load {ty}, ptr {accumulator}`)
            let selected = try self.preferred(node, item_kind, best, extracted, name == 'min')
            let retained = self.retain(Operand { kind: item_kind, value: selected })
            self.release(Operand { kind: item_kind, value: best, owned: managed })
            self.lines.append(`    store {ty} {retained}, ptr {accumulator}`)
            self.lines.append(`    br label %{kept}`)
            self.lines.append(`{kept}:`)
            self.release(next)
            self.lines.append(`    br label %{pull}`)
        if tests:
            self.lines.append(`{decided}:`)
            self.store_reduction(kind, name == 'some' ? 'true' : 'false', result_slot, fallible)
            self.lines.append(`    br label %{done}`)
        self.lines.append(`{failed}:`)
        if fallible:
            let failure = self.pack_result(kind, self.iterator_failure(iterator), success=false)
            self.lines.append(`    store {result_type} {failure}, ptr {result_slot}`)
            self.lines.append(`    br label %{done}`)
        else:
            self.trap('.reduction_changed', node.token)
        self.lines.append(`{empty}:`)
        if tests:
            self.store_reduction(kind, name == 'some' ? 'false' : 'true', result_slot, fallible)
        else if name == 'sum':
            let total = self.output(`load {ty}, ptr {accumulator}`)
            self.store_reduction(kind, total, result_slot, fallible)
        else:
            let some = `reduction_some{label}`
            let absent = `reduction_absent{label}`
            let stored = `reduction_stored{label}`
            let seen = self.output(`load i1, ptr {present}`)
            self.lines.append(`    br i1 {seen}, label %{some}, label %{absent}`)
            self.lines.append(`{some}:`)
            let best = self.output(`load {ty}, ptr {accumulator}`)
            # The result takes the value from the cleanup slot.
            self.lines.append(`    store {ty} zeroinitializer, ptr {accumulator}`)
            let option = try self.present_option(value_kind, Operand { kind: item_kind, value: best, owned: managed }, node)
            self.store_reduction(kind, option.value, result_slot, fallible)
            self.lines.append(`    br label %{stored}`)
            self.lines.append(`{absent}:`)
            self.store_reduction(kind, 'zeroinitializer', result_slot, fallible)
            self.lines.append(`    br label %{stored}`)
            self.lines.append(`{stored}:`)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{done}:`)
        let result = self.output(`load {result_type}, ptr {result_slot}`)
        self.release_temporaries(start)
        return Ok(Operand { kind: kind, value: result, owned: true })

    fn store_reduction(self, kind: string, value: string, slot: string, fallible: bool) -> None:
        let result = fallible ? self.pack_result(kind, value, success=true) : value
        self.lines.append(`    store {self.layouts.llvm_type(kind)} {result}, ptr {slot}`)
