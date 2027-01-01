    fn range_iterator(self, source: Node, element: string) -> Result[string, CodegenError]:
        return Ok(self.range_cursor(try self.range_source(source), element))

    fn range_cursor(self, bounds: RangeBounds, element: string) -> string:
        let inclusive = self.output(`zext i1 {bounds.inclusive} to i8`)
        if element == 'int64':
            self.native_declarations.set('sigil_range_iterator_new_i64', 'declare ptr @sigil_range_iterator_new_i64(i64, i64, i64, i8)')
            return self.output(`call ptr @sigil_range_iterator_new_i64(i64 {bounds.start}, i64 {bounds.stop}, i64 {bounds.stride}, i8 {inclusive})`)
        let suffix = element == 'byte' ? '_byte' : (element == 'int8' ? '_i8' : '')
        let callee = `sigil_range_iterator_new{suffix}`
        self.native_declarations.set(callee, `declare ptr @{callee}(i32, i32, i32, i8)`)
        let start = self.output(`trunc i64 {bounds.start} to i32`)
        let stop = self.output(`trunc i64 {bounds.stop} to i32`)
        let stride = self.output(`trunc i64 {bounds.stride} to i32`)
        return self.output(`call ptr @{callee}(i32 {start}, i32 {stop}, i32 {stride}, i8 {inclusive})`)

    fn source_iterator(self, source: Node, element: string) -> Result[Operand, CodegenError]:
        let kind = `Iterator[{element}]`
        let source_kind = self.node_kind(source)
        if source_kind.starts_with('range['):
            return Ok(Operand { kind: kind, value: try self.range_iterator(source, element), owned: true })
        if self.layouts.object_layout(source_kind) is LoweredClass or self.layouts.protocol_layout(source_kind) is LoweredProtocol:
            return self.class_iterator_value(source, 'iter', source.token)
        return self.iterator_operand(try self.expression(source), element, source)

    fn iterator_operand(self, value: Operand, element: string, source: Node) -> Result[Operand, CodegenError]:
        let kind = `Iterator[{element}]`
        let family = self.layouts.reference_family(value.kind)
        if value.kind.starts_with('range['):
            let cursor = self.range_cursor(self.range_operand_bounds(value), element)
            return Ok(Operand { kind: kind, value: cursor, owned: true })
        if family == 'iterator':
            return Ok(Operand { ...value, value: self.retain(value), owned: true })
        if family == 'map' and element.starts_with('Entry['):
            self.element_types.add(element)
            self.native_declarations.set('sigil_map_iterator_new', 'declare ptr @sigil_map_iterator_new(ptr, ptr, i64, i64)')
            let ty = self.layouts.llvm_type(element)
            let offset = `ptrtoint (ptr getelementptr ({ty}, ptr null, i32 0, i32 1) to i64)`
            let created = self.output(`call ptr @sigil_map_iterator_new(ptr {value.value}, ptr @{element_operations(element)}, i64 0, i64 {offset})`)
            self.release(value)
            return Ok(Operand { kind: kind, value: created, owned: true })
        if family not in ['list', 'array', 'set', 'tuple', 'string']:
            return Err(unsupported(source))
        self.element_types.add(element)
        let callee = `sigil_{family}_iterator_new`
        self.native_declarations.set(callee, `declare ptr @{callee}(ptr, ptr)`)
        let created = self.output(`call ptr @{callee}(ptr {value.value}, ptr @{element_operations(element)})`)
        self.release(value)
        return Ok(Operand { kind: kind, value: created, owned: true })

    fn iterator_pull(self, iterator: Operand, slot: string, item: string, empty: string, failed: string) -> None:
        self.native_declarations.set('sigil_iterator_next', 'declare i8 @sigil_iterator_next(ptr, ptr)')
        let status = self.output(`call i8 @sigil_iterator_next(ptr {iterator.value}, ptr {slot})`)
        self.lines.append(`    switch i8 {status}, label %{empty} [ i8 1, label %{item} i8 2, label %{failed} ]`)

    fn iterator_failure(self, iterator: Operand) -> string:
        self.native_declarations.set('sigil_pipeline_error', 'declare void @sigil_pipeline_error(ptr, ptr)')
        let ty = self.layouts.llvm_type(PIPELINE_ERROR_KIND)
        let slot = self.entry_slot(ty)
        self.lines.append(`    call void @sigil_pipeline_error(ptr {iterator.value}, ptr {slot})`)
        return self.output(`load {ty}, ptr {slot}`)

    fn iterator_next(self, iterator: Operand, kind: string, element: string, node: Node) -> Result[Operand, CodegenError]:
        let option = sum_parts(kind).get(0)
        let slot = self.entry_slot(self.layouts.element_storage_type(element))
        let label = self.next_label()
        let item = `next_item{label}`
        let empty = `next_empty{label}`
        let failed = `next_failed{label}`
        let done = `next_done{label}`
        self.iterator_pull(iterator, slot, item, empty, failed)
        self.lines.append(`{item}:`)
        let value = self.load_element(slot, element)
        let present = try self.present_option(option, Operand { kind: element, value: value, owned: true }, node)
        let success = self.pack_result(kind, present.value, success=true)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{empty}:`)
        let exhausted = self.pack_result(kind, 'zeroinitializer', success=true)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{failed}:`)
        let failure = self.pack_result(kind, self.iterator_failure(iterator), success=false)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{done}:`)
        let ty = self.layouts.llvm_type(kind)
        let result = self.output(`phi {ty} [ {success}, %{item} ], [ {exhausted}, %{empty} ], [ {failure}, %{failed} ]`)
        self.release(iterator)
        return Ok(Operand { kind: kind, value: result, owned: true })

    fn collect_iterator(self, iterator: Operand, kind: string, element: string, token: Token) -> Operand:
        self.element_types.add(element)
        let pointer = self.output(`call ptr @sigil_list_new(ptr @{element_operations(element)}, ptr null, i64 0)`)
        let missing = self.output(`icmp eq ptr {pointer}, null`)
        self.guard(missing, '.out_of_memory', token)
        let values = Operand { kind: sum_parts(kind).get(0), value: pointer, owned: true }
        let slot = self.entry_slot(self.layouts.element_storage_type(element))
        let label = self.next_label()
        let pull = `collect_pull{label}`
        let item = `collect_item{label}`
        let empty = `collect_empty{label}`
        let failed = `collect_failed{label}`
        let done = `collect_done{label}`
        self.lines.append(`    br label %{pull}`)
        self.lines.append(`{pull}:`)
        self.iterator_pull(iterator, slot, item, empty, failed)
        self.lines.append(`{item}:`)
        let status = self.output(`call i8 @sigil_list_append(ptr {pointer}, ptr {slot})`)
        let value = self.load_element(slot, element)
        self.release(Operand { kind: element, value: value, owned: true })
        self.check_status(status, token)
        self.lines.append(`    br label %{pull}`)
        self.lines.append(`{empty}:`)
        let success = self.pack_result(kind, pointer, success=true)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{failed}:`)
        self.release(values)
        let failure = self.pack_result(kind, self.iterator_failure(iterator), success=false)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{done}:`)
        let result = self.output(`phi {self.layouts.llvm_type(kind)} [ {success}, %{empty} ], [ {failure}, %{failed} ]`)
        self.release(iterator)
        return Operand { kind: kind, value: result, owned: true }

    fn class_iterator_value(self, source: Node, name: string, token: Token) -> Result[Operand, CodegenError]:
        let receiver = try self.expression(source)
        let selector = Node('CallExpression', name, token, [])
        return self.member_access(receiver, selector, token)

    fn reverse_iterator(self, iterator: Operand) -> Operand:
        self.native_declarations.set('sigil_iterator_reverse', 'declare void @sigil_iterator_reverse(ptr)')
        self.lines.append(`    call void @sigil_iterator_reverse(ptr {iterator.value})`)
        return iterator

    fn iterator_builtin(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let source = node.children.get(0)
        if (node.value in ['iter', 'reversed'] and (self.layouts.object_layout(self.node_kind(source)) is LoweredClass or
            self.layouts.protocol_layout(self.node_kind(source)) is LoweredProtocol)):
            return self.class_iterator_value(source, node.value, node.token)
        let element = iterator_element(kind)
        if node.value == 'next':
            element := option_part(sum_parts(kind).get(0))
        else if node.value == 'to_list':
            element := list_element(sum_parts(kind).get(0))
        if element == '' or element != 'none' and not self.layouts.available(element):
            return Err(unsupported(node))
        if node.value in ['take', 'skip']:
            for child in node.children:
                if child.kind == 'SpreadExpression':
                    let start = self.managed_slots.len()
                    let values = try self.builtin_operands(node, element)
                    if values.len() != 2:
                        return Err(unsupported(node))
                    let iterator = values.get(0)
                    let count = try self.coerce(values.get(1), 'int64', node)
                    return Ok(self.limited_iterator_adapter(node, iterator, element, kind, count, start))
        let spread = node.value in ['iter', 'next', 'to_list'] and (node.children.len() > 1 or source.kind == 'SpreadExpression')
        let iterator = (spread ? try self.iterator_operand(try self.unary_operand(node), element, node) :
                        try self.source_iterator(source, element))
        if node.value == 'iter':
            return Ok(iterator)
        if node.value == 'reversed':
            return Ok(self.reverse_iterator(iterator))
        if node.value == 'next':
            return self.iterator_next(iterator, kind, element, node)
        if node.value == 'to_list':
            return Ok(self.collect_iterator(iterator, kind, element, node.token))
        self.element_types.add(element)
        let start = self.managed_slots.len()
        self.hold_temporary(iterator)
        let argument = node.children.get(1)
        let count = try self.coerce(try self.expression(argument), 'int64', argument)
        return Ok(self.limited_iterator_adapter(node, iterator, element, kind, count, start))

    fn limited_iterator_adapter(self, node: Node, iterator: Operand, element: string, kind: string, count: string, start: int64) -> Operand:
        self.element_types.add(element)
        let callee = `sigil_{node.value}_iterator_new`
        self.native_declarations.set(callee, `declare ptr @{callee}(ptr, ptr, i64)`)
        let result = self.output(`call ptr @{callee}(ptr {iterator.value}, ptr @{element_operations(element)}, i64 {count})`)
        self.release_temporaries(start)
        return Operand { kind: kind, value: result, owned: true }

    fn iterator_for(self, node: Node, source: Node, element: string, delegate: bool = false,
                    supplied: Option[Operand] = None, split_entry: bool = false) -> Result[bool, CodegenError]:
        let output = self.effect_clause_output
        let result_kind = output is EffectClauseOutput ? output.computation_kind : self.returns
        if not result_kind.starts_with('Result['):
            return Err(unsupported(node))
        let iterator = supplied is Operand ? supplied : try self.source_iterator(source, element)
        self.hold_temporary(iterator)
        let storage = self.entry_slot(self.layouts.element_storage_type(element))
        let mapping = split_entry ? tuple_parts(element) : map_parts(self.node_kind(source))
        let map_loop = not delegate and mapping.len() == 2
        let two_bindings = not delegate and node.children.get(0).children.len() == 2
        let indexed = two_bindings and not map_loop
        let index_slot = indexed ? self.entry_slot('i64') : ''
        if indexed:
            self.lines.append(`    store i64 0, ptr {index_slot}`)
        let label = self.next_label()
        let checks = self.prepare_loop_contracts(delegate ? [] : leading_contracts(node.children.get(2).children))
        let condition = `iterator_test{label}`
        let body = `iterator_body{label}`
        let failed = `iterator_failed{label}`
        let done = `iterator_done{label}`
        self.lines.append(`    br label %{condition}`)
        self.lines.append(`{condition}:`)
        try self.check_loop_header(checks)
        # `break` also goes to `done`, so the exhaustion has a block of its own.
        let empty = `iterator_empty{label}`
        self.iterator_pull(iterator, storage, body, empty, failed)
        self.lines.append(`{empty}:`)
        if not delegate:
            self.cover_entry('for', node, 1)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{failed}:`)
        let reason = Operand { kind: PIPELINE_ERROR_KIND, value: self.iterator_failure(iterator), owned: true }
        try self.emit_error(reason, node)
        self.lines.append(`{body}:`)
        if not delegate:
            self.cover_entry('for', node, 0)
        try self.check_loop_entry(checks)
        let value = self.load_element(storage, element)
        let item = Operand { kind: element, value: value, owned: true }
        if delegate:
            try self.yield_value(item, source)
            self.lines.append(`    br label %{condition}`)
        else:
            let operands: list[Operand] = []
            if map_loop:
                let ty = self.layouts.llvm_type(element)
                let key = self.output(`extractvalue {ty} {value}, 0`)
                operands.append(Operand { kind: mapping.get(0), value: key, owned: self.needs_storage(mapping.get(0)) })
                let payload = self.output(`extractvalue {ty} {value}, 1`)
                let associated = Operand { kind: mapping.get(1), value: payload, owned: self.needs_storage(mapping.get(1)) }
                if two_bindings:
                    operands.append(associated)
                else:
                    self.release(associated)
            else if indexed:
                let index = self.output(`load i64, ptr {index_slot}`)
                let next = self.output(`add i64 {index}, 1`)
                self.lines.append(`    store i64 {next}, ptr {index_slot}`)
                operands.append(Operand { kind: 'int64', value: index })
            if not map_loop:
                operands.append(item)
            try self.for_body(node, LoopLabels { entry: condition, exit: done, scope_start: self.managed_slots.len(),
                                                task_scope_depth: self.task_scopes.len() }, operands)
        self.lines.append(`{done}:`)
        let _ = self.managed_slots.pop()
        self.release(iterator)
        return Ok(false)

    fn iterator_arguments(self, node: Node) -> list[Node]:
        let arguments: list[Node] = []
        for argument in node.children:
            if argument.kind == 'SpreadExpression':
                let source = argument.children.get(0)
                if source.kind == 'TupleLiteral':
                    for item in source.children:
                        arguments.append(item)
                else:
                    for part in tuple_parts(self.node_kind(source)):
                        arguments.append(Node('TupleCallPart', part, argument.token, []))
            else:
                arguments.append(argument)
        return arguments

    fn iterator_callback(self, node: Node, kind: string, arguments: list[Node]) -> Result[Operand, CodegenError]:
        if arguments.len() != 2:
            return Err(unsupported(node))
        let callback = arguments.get(1)
        let parts = callable_parts(callback.kind == 'TupleCallPart' ? callback.value : self.node_kind(callback))
        if parts.len() != 2 or parts.get(1) == 'none':
            return Err(unsupported(callback))
        let input = parts.get(0)
        let output_kind = iterator_element(kind)
        let filter_values = node.value == 'filter'
        let start = self.managed_slots.len()
        let values = try self.builtin_operands(node, input)
        if values.len() != 2:
            return Err(unsupported(node))
        let iterator = values.get(0)
        let closure = values.get(1)
        let target = self.output(`extractvalue {CALLABLE_VALUE} {closure.value}, 0`)
        let environment = self.output(`extractvalue {CALLABLE_VALUE} {closure.value}, 1`)
        self.element_types.add(input)
        self.element_types.add(output_kind)
        let adapter = self.iterator_callback_adapter(input, parts.get(1), filter_values)
        let callee = `sigil_{node.value}_iterator_new`
        let parameters = filter_values ? 'ptr, ptr, ptr, ptr, ptr' : 'ptr, ptr, ptr, ptr, ptr, ptr'
        self.native_declarations.set(callee, `declare ptr @{callee}({parameters})`)
        let output_ops = filter_values ? '' : `ptr @{element_operations(output_kind)}, `
        let result = self.output(`call ptr @{callee}(ptr {iterator.value}, ptr @{element_operations(input)}, {output_ops}ptr @{adapter}, ptr {target}, ptr {environment})`)
        self.release_temporaries(start)
        return Ok(Operand { kind: kind, value: result, owned: true })

    fn iterator_callback_adapter(self, input: string, result: string, filter_values: bool) -> string:
        let purpose = filter_values ? 'filter' : 'transform'
        let name = `.sigil.{purpose}.{encoding.hex(encoding.utf8(qualified(input, result)))}`
        if self.native_declarations.get(name) is None:
            let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                         self.element_types, self.native_declarations, self.global_slots)
            let value = emitter.load_element('%input', input)
            let converted = emitter.output(`call {self.layouts.llvm_type(result)} %function(ptr %environment, ptr null, ptr null, {self.layouts.payload_type(input)} {value})`)
            if filter_values:
                let status = emitter.output(`zext i1 {converted} to i8`)
                emitter.lines.append(`    ret i8 {status}`)
            else:
                emitter.store_element('%output', result, converted)
                emitter.lines.append('    ret i8 1')
            let header = `internal i8 @{name}(ptr %function, ptr %environment, ptr %input, ptr %output)`
            self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return name
