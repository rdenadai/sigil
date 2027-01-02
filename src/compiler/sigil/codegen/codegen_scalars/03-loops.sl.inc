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
                if binding.kind != 'WildcardPattern':
                    let names: map[string, Operand] = {}
                    try self.test_pattern(binding, Operand { ...operand, owned: false }, '', names)
                    for name, value in names:
                        self.bind(name, value)
                self.release(operand)
        self.loops.append(labels)
        let statements = node.children.get(2).children
        let terminated = try self.block(after_contracts(statements, leading_contracts(statements).len()), scoped=false)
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
        let holder = self.hold_temporary(owned)
        let checks = self.prepare_loop_contracts(leading_contracts(node.children.get(2).children))
        let bindings = node.children.get(0).children
        let read_associated = family == 'map' and bindings.len() == 2 and bindings.get(1).kind != 'WildcardPattern'
        let index_slot = self.entry_slot('i64')
        let storage = family == 'junction' ? 'null' : self.entry_slot(self.layouts.element_storage_type(element))
        let associated_slot = read_associated ? self.entry_slot(self.layouts.element_storage_type(associated)) : 'null'
        let label = self.next_label()
        let condition = `for_test{label}`
        let body = `for_body{label}`
        let step = `for_step{label}`
        let done = `for_done{label}`
        self.lines.append(`    store i64 0, ptr {index_slot}`)
        self.lines.append(`    br label %{condition}`)
        self.lines.append(`{condition}:`)
        try self.check_loop_header(checks)
        let index = self.output(`load i64, ptr {index_slot}`)
        let length = ''
        # A resumed frame enters the loop without the values above it.
        if self.resumable is ResumableFrames:
            owned := Operand { ...owned, value: self.output(`load {self.layouts.llvm_type(owned.kind)}, ptr {holder}`) }
        if family == 'junction':
            self.native_declarations.set('sigil_junction_length', 'declare i64 @sigil_junction_length(ptr)')
            length := self.output(`call i64 @sigil_junction_length(ptr {owned.value})`)
        else:
            length := self.collection_length(owned)
        let more = self.output(`icmp ult i64 {index}, {length}`)
        self.cover_outcome('for', node, more)
        self.lines.append(`    br i1 {more}, label %{body}, label %{done}`)
        self.lines.append(`{body}:`)
        try self.check_loop_entry(checks)
        let value = 'null'
        if family == 'junction':
            if bindings.get(0).kind != 'WildcardPattern':
                value := self.junction_at(owned.value, index, source.token)
        else if family == 'map':
            let _ = self.output(`call i8 @sigil_map_entry_at(ptr {owned.value}, i64 {index}, ptr {storage}, ptr {associated_slot})`)
        else:
            let storage_family = self.layouts.reference_family(initial.kind)
            let access = storage_family == 'list' ? list_access_name(element, 'get') : `sigil_{storage_family}_get`
            let _ = self.output(`call i8 @{access}(ptr {owned.value}, i64 {index}, ptr {storage})`)
        if family != 'junction':
            value := self.load_element(storage, element)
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
        try self.for_body(node, LoopLabels { entry: step, exit: done, scope_start: self.managed_slots.len(),
                                            task_scope_depth: self.task_scopes.len() }, operands)
        self.lines.append(`{step}:`)
        let position = self.output(`load i64, ptr {index_slot}`)
        let next = self.output(`add i64 {position}, 1`)
        self.lines.append(`    store i64 {next}, ptr {index_slot}`)
        self.lines.append(`    br label %{condition}`)
        self.lines.append(`{done}:`)
        if self.resumable is ResumableFrames:
            owned := Operand { ...owned, value: self.output(`load {self.layouts.llvm_type(owned.kind)}, ptr {holder}`) }
        let _ = self.managed_slots.pop()
        self.release(owned)
        return Ok(false)

    fn range_number(self, node: Node) -> Result[string, CodegenError]:
        return self.coerce(try self.expression(node), 'int64', node)

    # A zero next offset ends iteration. Guard the byte load by the byte
    # length, not a terminator: a NUL inside the text is a valid character.
    fn next_string_scalar(self, text: string, offset: string, storage: string) -> string:
        let label = self.next_label()
        let present = self.output(`icmp ne ptr {text}, null`)
        self.lines.append(`    br i1 {present}, label %scalar_bounds{label}, label %scalar_runtime{label}`)
        self.lines.append(`scalar_bounds{label}:`)
        let length_ptr = self.output(`getelementptr inbounds {STRING_HEADER}, ptr {text}, i32 0, i32 1`)
        let length = self.output(`load i64, ptr {length_ptr}`)
        let inside = self.output(`icmp ult i64 {offset}, {length}`)
        self.lines.append(`    br i1 {inside}, label %scalar_byte{label}, label %scalar_runtime{label}`)
        self.lines.append(`scalar_byte{label}:`)
        let data = self.output(`load ptr, ptr {text}`)
        let address = self.output(`getelementptr inbounds i8, ptr {data}, i64 {offset}`)
        let first = self.output(`load i8, ptr {address}`)
        let ascii = self.output(`icmp ult i8 {first}, 128`)
        self.lines.append(`    br i1 {ascii}, label %scalar_ascii{label}, label %scalar_runtime{label}`)
        self.lines.append(`scalar_ascii{label}:`)
        let scalar = self.output(`zext i8 {first} to i32`)
        self.lines.append(`    store i32 {scalar}, ptr {storage}`)
        let advanced = self.output(`add i64 {offset}, 1`)
        self.lines.append(`    br label %scalar_done{label}`)
        self.lines.append(`scalar_runtime{label}:`)
        let decoded = self.output(`call i64 @sigil_string_next_scalar(ptr {text}, i64 {offset}, ptr {storage})`)
        self.lines.append(`    br label %scalar_done{label}`)
        self.lines.append(`scalar_done{label}:`)
        return self.output(`phi i64 [ {advanced}, %scalar_ascii{label} ], [ {decoded}, %scalar_runtime{label} ]`)

    fn string_for(self, node: Node, source: Node) -> Result[bool, CodegenError]:
        let initial = try self.expression(source)
        let owned = Operand { kind: 'string', value: self.retain(initial), owned: true }
        let holder = self.hold_temporary(owned)
        let checks = self.prepare_loop_contracts(leading_contracts(node.children.get(2).children))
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
        try self.check_loop_header(checks)
        let position = self.output(`load i64, ptr {offset}`)
        # A resumed frame enters the loop without the values above it.
        if self.resumable is ResumableFrames:
            owned := Operand { ...owned, value: self.output(`load ptr, ptr {holder}`) }
        let next = self.next_string_scalar(owned.value, position, storage)
        let more = self.output(`icmp ne i64 {next}, 0`)
        self.cover_outcome('for', node, more)
        self.lines.append(`    br i1 {more}, label %{body}, label %{done}`)
        self.lines.append(`{body}:`)
        try self.check_loop_entry(checks)
        self.lines.append(`    store i64 {next}, ptr {offset}`)
        let value = self.output(`load i32, ptr {storage}`)
        let item = Operand { kind: 'char', value: value }
        let operands = [item]
        if indexed:
            let index = self.output(`load i64, ptr {index_slot}`)
            let following = self.output(`add i64 {index}, 1`)
            self.lines.append(`    store i64 {following}, ptr {index_slot}`)
            operands.insert(0, Operand { kind: 'int64', value: index })
        try self.for_body(node, LoopLabels { entry: condition, exit: done, scope_start: self.managed_slots.len(),
                                            task_scope_depth: self.task_scopes.len() }, operands)
        self.lines.append(`{done}:`)
        if self.resumable is ResumableFrames:
            owned := Operand { ...owned, value: self.output(`load ptr, ptr {holder}`) }
        let _ = self.managed_slots.pop()
        self.release(owned)
        return Ok(false)

    fn inline_range(self, source: Node) -> bool:
        if source.kind == 'RangeExpression':
            return true
        if source.kind != 'CallExpression' or source.value != 'range':
            return false
        let annotation = self.kinds.get(key(source.kind, source.token, source.value))
        return (annotation is Annotation and annotation.reference_module == '' and
            self.signatures.get(qualified(self.scope, 'range')) is None)

    fn equal_ranges(self, kind: string, left: string, right: string) -> string:
        # Inactive aggregate payloads are null and may participate in equality.
        let same = self.output(`icmp eq ptr {left}, {right}`)
        let left_present = self.output(`icmp ne ptr {left}, null`)
        let right_present = self.output(`icmp ne ptr {right}, null`)
        let compare = self.output(`and i1 {left_present}, {right_present}`)
        let label = self.next_label()
        self.lines.append(`    br i1 {compare}, label %compare_ranges{label}, label %absent_range{label}`)
        self.lines.append(`absent_range{label}:`)
        self.lines.append(`    br label %ranges_compared{label}`)
        self.lines.append(`compare_ranges{label}:`)
        let suffix = kind == 'range[int64]' ? '_i64' : ''
        let status = self.output(`call i8 @sigil_range_equals{suffix}(ptr {left}, ptr {right})`)
        let equal = self.output(`icmp ne i8 {status}, 0`)
        self.lines.append(`    br label %ranges_compared{label}`)
        self.lines.append(`ranges_compared{label}:`)
        return self.output(`phi i1 [ {same}, %absent_range{label} ], [ {equal}, %compare_ranges{label} ]`)

    fn range_bounds(self, source: Node) -> Result[RangeBounds, CodegenError]:
        for argument in source.children:
            if argument.kind == 'SpreadExpression':
                let first = self.managed_slots.len()
                let values = try self.builtin_operands(source)
                let count = values.len()
                if count < 1 or count > 3:
                    return Err(unsupported(source))
                let start = count == 1 ? '0' : try self.coerce(values.get(0), 'int64', source)
                let stop = try self.coerce(values.get(count == 1 ? 0 : 1), 'int64', source)
                let stride = count == 3 ? try self.coerce(values.get(2), 'int64', source) : '1'
                self.release_temporaries(first)
                if count == 3:
                    let zero = self.output(`icmp eq i64 {stride}, 0`)
                    self.guard(zero, '.zero_step', source.children.get(source.children.len() - 1).token)
                let forward = self.output(`icmp sgt i64 {stride}, 0`)
                return Ok(RangeBounds { start: start, stop: stop, stride: stride, forward: forward, inclusive: 'false' })
        let count = source.children.len()
        if count < 1 or count > 3:
            return Err(unsupported(source))
        let start = count == 1 ? '0' : try self.range_number(source.children.get(0))
        let stop = try self.range_number(source.children.get(count == 1 ? 0 : 1))
        let stride = '1'
        if count == 3:
            let written_step = source.children.get(2)
            stride := try self.range_number(written_step)
            let zero = self.output(`icmp eq i64 {stride}, 0`)
            self.guard(zero, '.zero_step', source.token)
        else if source.kind == 'RangeExpression':
            let descending = self.output(`icmp sgt i64 {start}, {stop}`)
            stride := self.output(`select i1 {descending}, i64 -1, i64 1`)
        let forward = self.output(`icmp sgt i64 {stride}, 0`)
        return Ok(RangeBounds { start: start, stop: stop, stride: stride, forward: forward,
            inclusive: source.kind == 'RangeExpression' and source.value == '..=' ? 'true' : 'false' })

    fn range_value(self, source: Node, kind: string) -> Result[Operand, CodegenError]:
        return Ok(self.materialize_range(try self.range_bounds(source), kind))

    fn materialize_range(self, bounds: RangeBounds, kind: string) -> Operand:
        let inclusive = self.output(`zext i1 {bounds.inclusive} to i8`)
        if kind == 'range[int64]':
            self.native_declarations.set('sigil_range_new_i64', 'declare ptr @sigil_range_new_i64(i64, i64, i64, i8)')
            let result = self.output(`call ptr @sigil_range_new_i64(i64 {bounds.start}, i64 {bounds.stop}, i64 {bounds.stride}, i8 {inclusive})`)
            return Operand { kind: kind, value: result, owned: true }
        let start = self.output(`trunc i64 {bounds.start} to i32`)
        let stop = self.output(`trunc i64 {bounds.stop} to i32`)
        let stride = self.output(`trunc i64 {bounds.stride} to i32`)
        self.native_declarations.set('sigil_range_new', 'declare ptr @sigil_range_new(i32, i32, i32, i8)')
        let result = self.output(`call ptr @sigil_range_new(i32 {start}, i32 {stop}, i32 {stride}, i8 {inclusive})`)
        return Operand { kind: kind, value: result, owned: true }

    fn read_range_bound(self, range: Operand, index: int64) -> string:
        let wide = range.kind == 'range[int64]'
        let ty = wide ? 'i64' : 'i32'
        # These are the payload views of SigilRange and SigilRange64 in iterator.c.
        let shape = `\{ {ty}, {ty}, {ty}, i8 \}`
        let slot = self.output(`getelementptr inbounds {shape}, ptr {range.value}, i32 0, i32 {index}`)
        if index == 3:
            let value = self.output(`load i8, ptr {slot}`)
            return self.output(`icmp ne i8 {value}, 0`)
        let value = self.output(`load {ty}, ptr {slot}`)
        return wide ? value : self.output(`sext i32 {value} to i64`)

    fn range_source(self, source: Node) -> Result[RangeBounds, CodegenError]:
        if self.inline_range(source):
            return self.range_bounds(source)
        let value = try self.expression(source)
        if not value.kind.starts_with('range['):
            return Err(unsupported(source))
        return Ok(self.range_operand_bounds(value))

    fn range_operand_bounds(self, value: Operand) -> RangeBounds:
        let start = self.read_range_bound(value, 0)
        let stop = self.read_range_bound(value, 1)
        let stride = self.read_range_bound(value, 2)
        let inclusive = self.read_range_bound(value, 3)
        self.release(value)
        let forward = self.output(`icmp sgt i64 {stride}, 0`)
        return RangeBounds { start: start, stop: stop, stride: stride, forward: forward, inclusive: inclusive }

    fn range_before_stop(self, bounds: RangeBounds, item: string) -> string:
        let increasing = self.output(`icmp slt i64 {item}, {bounds.stop}`)
        let decreasing = self.output(`icmp sgt i64 {item}, {bounds.stop}`)
        let before = self.output(`select i1 {bounds.forward}, i1 {increasing}, i1 {decreasing}`)
        let at_stop = self.output(`icmp eq i64 {item}, {bounds.stop}`)
        let at_end = self.output(`and i1 {bounds.inclusive}, {at_stop}`)
        return self.output(`or i1 {before}, {at_end}`)

    # Keep a separate entered flag and the number of trips *after* the
    # first. Even the full inclusive int64 domain fits in that representation.
    # The loop back edge then depends only on the remaining count, letting
    # LLVM vectorize without a stride-direction test inside the loop.
    fn range_trip(self, source: Node, bounds: RangeBounds) -> tuple[string, string]:
        let low = self.output(`select i1 {bounds.forward}, i64 {bounds.start}, i64 {bounds.stop}`)
        let high = self.output(`select i1 {bounds.forward}, i64 {bounds.stop}, i64 {bounds.start}`)
        let exclusive = self.output(`xor i1 {bounds.inclusive}, true`)
        let before = self.output(`icmp slt i64 {low}, {high}`)
        let within = self.output(`icmp sle i64 {low}, {high}`)
        let entered = self.output(`select i1 {exclusive}, i1 {before}, i1 {within}`)
        let span = self.output(`sub i64 {high}, {low}`)
        let adjust = self.output(`zext i1 {exclusive} to i64`)
        let distance = self.output(`sub i64 {span}, {adjust}`)
        if source.kind == 'RangeExpression':
            return (entered, distance)
        # Unsigned division handles both a span across zero and INT64_MIN.
        let negative = self.output(`sub i64 0, {bounds.stride}`)
        let step = self.output(`select i1 {bounds.forward}, i64 {bounds.stride}, i64 {negative}`)
        return (entered, self.output(`udiv i64 {distance}, {step}`))

    fn range_for(self, node: Node, source: Node, element: string) -> Result[bool, CodegenError]:
        let bounds = try self.range_source(source)
        let checks = self.prepare_loop_contracts(leading_contracts(node.children.get(2).children))
        let binding = node.children.get(0).children.get(0)
        let variable = binding.kind == 'IdentifierPattern' ? binding.value : ''
        let outer = self.values
        let position = self.entry_slot('i64')
        let active = self.entry_slot('i1')
        let remaining = self.entry_slot('i64')
        let stride = self.resumable is ResumableFrames ? self.entry_slot('i64') : ''
        if stride != '':
            self.lines.append(`    store i64 {bounds.stride}, ptr {stride}`)
        let label = self.next_label()
        let condition = `range_test{label}`
        let body = `range_body{label}`
        let step = `range_step{label}`
        let next_block = `range_next{label}`
        let done = `range_done{label}`
        self.lines.append(`    store i64 {bounds.start}, ptr {position}`)
        if not self.inline_range(source):
            let zero = self.output(`icmp eq i64 {bounds.stride}, 0`)
            self.guard(zero, '.zero_step', source.token)
        let (entered, more) = self.range_trip(source, bounds)
        self.lines.append(`    store i1 {entered}, ptr {active}`)
        self.lines.append(`    store i64 {more}, ptr {remaining}`)
        self.lines.append(`    br label %{condition}`)
        self.lines.append(`{condition}:`)
        let current = self.output(`load i64, ptr {position}`)
        if checks.len() != 0:
            let fits = self.bind_range_contract_value(variable, element, current)
            try self.check_loop_header(checks, variable, fits)
        let enters = self.output(`load i1, ptr {active}`)
        self.cover_outcome('for', node, enters)
        self.lines.append(`    br i1 {enters}, label %{body}, label %{done}`)
        self.lines.append(`{body}:`)
        try self.check_loop_entry(checks)
        self.values := outer
        let value = element == 'int64' ? current : self.output(`trunc i64 {current} to {self.layouts.llvm_type(element)}`)
        try self.for_body(node, LoopLabels { entry: step, exit: done, scope_start: self.managed_slots.len(),
                                            task_scope_depth: self.task_scopes.len() },
                          [Operand { kind: element, value: value }])
        self.lines.append(`{step}:`)
        let old = self.output(`load i64, ptr {position}`)
        let by = stride == '' ? bounds.stride : self.output(`load i64, ptr {stride}`)
        let next = ''
        if checks.len() != 0:
            # A final contract can observe the first value outside the
            # range, but only when that value fits in the counter.
            let stepped = self.output(`call \{ i64, i1 \} @llvm.sadd.with.overflow.i64(i64 {old}, i64 {by})`)
            let overflowed = self.output(`extractvalue \{ i64, i1 \} {stepped}, 1`)
            let overflow = `range_overflow{label}`
            self.lines.append(`    br i1 {overflowed}, label %{overflow}, label %{next_block}`)
            self.lines.append(`{overflow}:`)
            try self.check_loop_header(checks, variable, 'false')
            self.lines.append(`    br label %{done}`)
            self.lines.append(`{next_block}:`)
            next := self.output(`extractvalue \{ i64, i1 \} {stepped}, 0`)
        else:
            # The only value allowed to wrap is the unused last update.
            next := self.output(`add i64 {old}, {by}`)
        let count = self.output(`load i64, ptr {remaining}`)
        let after = self.output(`sub i64 {count}, 1`)
        let again = self.output(`icmp ne i64 {count}, 0`)
        self.lines.append(`    store i64 {after}, ptr {remaining}`)
        self.lines.append(`    store i1 {again}, ptr {active}`)
        self.lines.append(`    store i64 {next}, ptr {position}`)
        self.lines.append(`    br label %{condition}`)
        self.lines.append(`{done}:`)
        return Ok(false)

    fn bind_range_contract_value(self, name: string, kind: string, current: string) -> string:
        if name == '':
            return 'true'
        let ty = self.layouts.llvm_type(kind)
        let value = kind == 'int64' ? current : self.output(`trunc i64 {current} to {ty}`)
        let slot = self.entry_slot(ty)
        self.lines.append(`    store {ty} {value}, ptr {slot}`)
        self.values := self.values.clone()
        self.values.set(name, StorageSlot { kind: kind, address: slot })
        if kind == 'int64':
            return 'true'
        let extended = self.output(`{kind == 'byte' ? 'zext' : 'sext'} {ty} {value} to i64`)
        return self.output(`icmp eq i64 {current}, {extended}`)

    fn for_statement(self, node: Node) -> Result[bool, CodegenError]:
        let source = node.children.get(1)
        let kind = self.node_kind(source)
        if junction_kind(kind):
            return self.collection_for(node, source, 'junction', kind)
        let iterator = iterator_element(kind)
        if iterator != '':
            return self.iterator_for(node, source, iterator)
        let details = self.kinds.get(key(node.kind, node.token, node.value))
        if details is Annotation and details.reference_module in ['@object-iterator', '@object-entry-iterator']:
            let cursor = try self.class_iterator_value(source, details.variant, source.token)
            return self.iterator_for(node, source, self.resolve_kind(details.reference_name), supplied=cursor,
                                     split_entry=details.reference_module == '@object-entry-iterator')
        if details is Annotation and details.reference_module == '@bound-iterator':
            let element = self.resolve_kind(details.reference_name)
            if self.layouts.object_layout(kind) is LoweredClass:
                let cursor = try self.class_iterator_value(source, 'iter', source.token)
                return self.iterator_for(node, source, element, supplied=cursor, split_entry=details.variant == 'entry')
            return self.iterator_for(node, source, element, split_entry=details.variant == 'entry')
        if self.generator_kind != '' and details is Annotation and details.reference_module == '@generator-cursor':
            let element = self.resolve_kind(details.reference_name)
            if element == '':
                return Err(unsupported(node))
            return self.iterator_for(node, source, element)
        let tuple_element = variadic_tuple_element(kind)
        if tuple_element != '':
            return self.collection_for(node, source, 'tuple', tuple_element)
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
        if refinement_storage(kind) == 'string':
            return self.string_for(node, source)
        if kind.starts_with('range['):
            return self.range_for(node, source, kind.slice(6, kind.len() - 1))
        return Err(unsupported(node))
