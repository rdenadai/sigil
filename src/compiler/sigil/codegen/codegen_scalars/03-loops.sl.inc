    fn for_body(self, node: Node, labels: LoopLabels, operands: list[Operand]) -> Result[None, CodegenError]:
        let before = self.values
        self.values := {}
        for name, slot in before:
            self.values.set(name, slot)
        let bindings = node.children.get(0).children
        for index in 0..bindings.len():
            let binding = bindings.get(index)
            let operand = operands.get(index)
            if binding.kind == 'IdentifierPattern':
                self.bind(binding.value, operand)
            else:
                self.release(operand)
        self.loops.append(labels)
        let terminated = try self.block(node.children.get(2).children, scoped=false)
        let _ = self.loops.pop()
        if not terminated:
            self.unwind(labels.scope_start)
            self.lines.append(`    br label %{labels.entry}`)
        loop self.managed_slots.len() > labels.scope_start:
            let _ = self.managed_slots.pop()
        self.values := before
        return Ok(None)

    fn collection_for(self, node: Node, source: Node, family: string, element: string, associated: string = '') -> Result[bool, CodegenError]:
        let initial = try self.expression(source)
        let owned = Operand { kind: initial.kind, value: self.retain(initial), owned: true }
        self.hold_temporary(owned)
        let bindings = node.children.get(0).children
        let read_associated = family == 'map' and bindings.len() == 2 and bindings.get(1).kind == 'IdentifierPattern'
        let index_slot = self.entry_slot('i64')
        let storage = self.entry_slot(self.layouts.element_storage_type(element))
        let associated_slot = read_associated ? self.entry_slot(self.layouts.element_storage_type(associated)) : 'null'
        let label = self.next_label()
        let condition = `for_test{label}`
        let body = `for_body{label}`
        let step = `for_step{label}`
        let done = `for_done{label}`
        self.lines.append(`    store i64 0, ptr {index_slot}`)
        self.lines.append(`    br label %{condition}`)
        self.lines.append(`{condition}:`)
        let index = self.output(`load i64, ptr {index_slot}`)
        let length = self.collection_length(owned)
        let more = self.output(`icmp ult i64 {index}, {length}`)
        self.lines.append(`    br i1 {more}, label %{body}, label %{done}`)
        self.lines.append(`{body}:`)
        if family == 'map':
            let _ = self.output(`call i8 @sigil_map_entry_at(ptr {owned.value}, i64 {index}, ptr {storage}, ptr {associated_slot})`)
        else:
            let access = family == 'list' ? list_access_name(element, 'get') : `sigil_{family}_get`
            let _ = self.output(`call i8 @{access}(ptr {owned.value}, i64 {index}, ptr {storage})`)
        let value = self.load_element(storage, element)
        let item = Operand { kind: element, value: value, owned: self.needs_storage(element) }
        let operands = [item]
        if bindings.len() == 2:
            if read_associated:
                let loaded = self.load_element(associated_slot, associated)
                operands.append(Operand { kind: associated, value: loaded, owned: self.needs_storage(associated) })
            else if family == 'map':
                operands.append(Operand { kind: 'none', value: '' })
            else:
                operands.insert(0, Operand { kind: 'int64', value: index })
        try self.for_body(node, LoopLabels { entry: step, exit: done, scope_start: self.managed_slots.len() }, operands)
        self.lines.append(`{step}:`)
        let position = self.output(`load i64, ptr {index_slot}`)
        let next = self.output(`add i64 {position}, 1`)
        self.lines.append(`    store i64 {next}, ptr {index_slot}`)
        self.lines.append(`    br label %{condition}`)
        self.lines.append(`{done}:`)
        let _ = self.managed_slots.pop()
        self.release(owned)
        return Ok(false)

    fn range_number(self, node: Node) -> Result[string, CodegenError]:
        return self.coerce(try self.expression(node), 'int64', node)

    fn string_for(self, node: Node, source: Node) -> Result[bool, CodegenError]:
        let initial = try self.expression(source)
        let owned = Operand { kind: 'string', value: self.retain(initial), owned: true }
        self.hold_temporary(owned)
        let offset = self.entry_slot('i64')
        let storage = self.entry_slot('i32')
        let indexed = node.children.get(0).children.len() == 2
        let index_slot = indexed ? self.entry_slot('i64') : ''
        let label = self.next_label()
        let condition = `string_test{label}`
        let body = `string_body{label}`
        let done = `string_done{label}`
        self.lines.append(`    store i64 0, ptr {offset}`)
        if indexed:
            self.lines.append(`    store i64 0, ptr {index_slot}`)
        self.lines.append(`    br label %{condition}`)
        self.lines.append(`{condition}:`)
        let position = self.output(`load i64, ptr {offset}`)
        let next = self.output(`call i64 @sigil_string_next_scalar(ptr {owned.value}, i64 {position}, ptr {storage})`)
        let more = self.output(`icmp ne i64 {next}, 0`)
        self.lines.append(`    br i1 {more}, label %{body}, label %{done}`)
        self.lines.append(`{body}:`)
        self.lines.append(`    store i64 {next}, ptr {offset}`)
        let value = self.output(`load i32, ptr {storage}`)
        let item = Operand { kind: 'char', value: value }
        let operands = [item]
        if indexed:
            let index = self.output(`load i64, ptr {index_slot}`)
            let following = self.output(`add i64 {index}, 1`)
            self.lines.append(`    store i64 {following}, ptr {index_slot}`)
            operands.insert(0, Operand { kind: 'int64', value: index })
        try self.for_body(node, LoopLabels { entry: condition, exit: done, scope_start: self.managed_slots.len() }, operands)
        self.lines.append(`{done}:`)
        let _ = self.managed_slots.pop()
        self.release(owned)
        return Ok(false)

    fn inline_range(self, source: Node) -> bool:
        return source.kind == 'RangeExpression' or (source.kind == 'CallExpression' and source.value == 'range' and
            self.signatures.get(qualified(self.scope, 'range')) is None)

    fn range_bounds(self, source: Node) -> Result[RangeBounds, CodegenError]:
        let count = source.children.len()
        let start = count == 1 ? '0' : try self.range_number(source.children.get(0))
        let stop = try self.range_number(source.children.get(count == 1 ? 0 : 1))
        let stride = '1'
        if count == 3:
            let written_step = source.children.get(2)
            stride := try self.range_number(written_step)
            let zero = self.output(`icmp eq i64 {stride}, 0`)
            self.guard(zero, '.zero_step', written_step.token)
        else if source.kind == 'RangeExpression':
            let descending = self.output(`icmp sgt i64 {start}, {stop}`)
            stride := self.output(`select i1 {descending}, i64 -1, i64 1`)
        let forward = self.output(`icmp sgt i64 {stride}, 0`)
        return Ok(RangeBounds { start: start, stop: stop, stride: stride, forward: forward,
            inclusive: source.kind == 'RangeExpression' and source.value == '..=' })

    fn range_before_stop(self, bounds: RangeBounds, item: string) -> string:
        let less = bounds.inclusive ? 'sle' : 'slt'
        let greater = bounds.inclusive ? 'sge' : 'sgt'
        let increasing = self.output(`icmp {less} i64 {item}, {bounds.stop}`)
        let decreasing = self.output(`icmp {greater} i64 {item}, {bounds.stop}`)
        return self.output(`select i1 {bounds.forward}, i1 {increasing}, i1 {decreasing}`)

    fn range_for(self, node: Node, source: Node, element: string) -> Result[bool, CodegenError]:
        let bounds = try self.range_bounds(source)
        let position = self.entry_slot('i64')
        let label = self.next_label()
        let condition = `range_test{label}`
        let body = `range_body{label}`
        let step = `range_step{label}`
        let next_block = `range_next{label}`
        let done = `range_done{label}`
        self.lines.append(`    store i64 {bounds.start}, ptr {position}`)
        self.lines.append(`    br label %{condition}`)
        self.lines.append(`{condition}:`)
        let current = self.output(`load i64, ptr {position}`)
        let enters = self.range_before_stop(bounds, current)
        self.lines.append(`    br i1 {enters}, label %{body}, label %{done}`)
        self.lines.append(`{body}:`)
        let value = element == 'int64' ? current : self.output(`trunc i64 {current} to {self.layouts.llvm_type(element)}`)
        try self.for_body(node, LoopLabels { entry: step, exit: done, scope_start: self.managed_slots.len() },
                          [Operand { kind: element, value: value }])
        self.lines.append(`{step}:`)
        let old = self.output(`load i64, ptr {position}`)
        let stepped = self.output(`call \{ i64, i1 \} @llvm.sadd.with.overflow.i64(i64 {old}, i64 {bounds.stride})`)
        let overflowed = self.output(`extractvalue \{ i64, i1 \} {stepped}, 1`)
        self.lines.append(`    br i1 {overflowed}, label %{done}, label %{next_block}`)
        self.lines.append(`{next_block}:`)
        let next = self.output(`extractvalue \{ i64, i1 \} {stepped}, 0`)
        self.lines.append(`    store i64 {next}, ptr {position}`)
        self.lines.append(`    br label %{condition}`)
        self.lines.append(`{done}:`)
        return Ok(false)

    fn for_statement(self, node: Node) -> Result[bool, CodegenError]:
        let source = node.children.get(1)
        let kind = self.node_kind(source)
        let element = list_element(kind)
        if element != '':
            return self.collection_for(node, source, 'list', element)
        let fixed = array_parts(kind)
        if fixed.len() == 2:
            return self.collection_for(node, source, 'array', fixed.get(0))
        let member = set_element(kind)
        if member != '':
            return self.collection_for(node, source, 'set', member)
        let mapping = map_parts(kind)
        if mapping.len() == 2:
            return self.collection_for(node, source, 'map', mapping.get(0), mapping.get(1))
        if kind == 'string':
            return self.string_for(node, source)
        if kind.starts_with('range[') and self.inline_range(source):
            return self.range_for(node, source, kind.slice(6, kind.len() - 1))
        return Err(unsupported(node))
