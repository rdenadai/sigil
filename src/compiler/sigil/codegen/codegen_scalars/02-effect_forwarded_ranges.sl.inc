    # A partial handler resumes a callback which performs an operation
    # outside the handler. Split at that second operation, including the
    # arithmetic after it, before evaluating the next loop iteration.
    fn forwarded_range_requests(self, callback: Signature, clause: Node, returned: Node,
                                placeholders: list[string]) -> list[Node]:
        let original = [returned]
        if callback.body.len() != 2 or clause.children.len() not in [4, 5]:
            return original
        let offset = clause.children.len() - 4
        let binding = callback.body.get(0)
        let completed = callback.body.get(1)
        let repeat_loop = clause.children.get(offset)
        let finish = clause.children.get(offset + 1)
        if (binding.kind != 'VariableDeclaration' or completed.kind != 'ReturnStatement' or
            completed.children.len() != 1 or repeat_loop.kind not in ['ForStatement', 'LoopStatement'] or
            finish.kind != 'ReturnStatement' or finish.children.len() != 1 or
            not self.suspension_input_call(finish.children.get(0))):
            return original
        let initial = binding.children.get(binding.children.len() - 1)
        if (initial.kind != 'PerformExpression' or initial.children.len() != 1 or
            self.effect_key(initial.children.get(0)) != self.effect_key(clause.children.get(offset + 2))):
            return original
        let suffix = completed.children.get(0)
        let next = suffix
        if suffix.kind == 'BinaryExpression' and suffix.children.get(0).kind == 'Identifier' and suffix.children.get(0).value == binding.value:
            next := suffix.children.get(1)
        if (next.kind != 'PerformExpression' or next.children.len() == 0 or
            self.effect_key(next.children.get(next.children.len() - 1)) == self.effect_key(initial.children.get(0))):
            return original
        for index in 0..(next.children.len() - 1):
            let input = next.children.get(index)
            if input.kind != 'Identifier' or input.value != binding.value:
                return original
        let commands: list[Node] = []
        let after: list[Node] = []
        let selected = repeat_loop
        if offset == 0:
            let forwarded = self.forward_item_request(repeat_loop, finish, binding, suffix, next, placeholders)
            if forwarded.len() != 0:
                return forwarded
        else if repeat_loop.kind == 'LoopStatement':
            let counter = clause.children.get(0)
            if (counter.kind != 'VariableDeclaration' or self.node_kind(counter) != 'int32' or
                counter.children.len() == 0 or repeat_loop.children.len() != 2 or
                self.references_loop_index([finish], counter.value)):
                return original
            let converted = self.resume_counter_range(counter, repeat_loop)
            if converted is not Node:
                return original
            selected := converted
        else:
            let initial_state = clause.children.get(0)
            let singleton = self.singleton_range_resume(repeat_loop, initial_state, after)
            if singleton is not Node:
                return original
            commands.append(initial_state)
            selected := singleton
        let values = self.literal_resume_indices(selected)
        if values.len() == 0:
            return original
        for value in values:
            let id = key(value.kind, value.token, value.value)
            if self.kinds.get(id) is None:
                placeholders.append(id)
                self.kinds.set(id, Annotation { kind: value.kind, token: value.token, value: value.value,
                                                inferred: self.node_kind(binding) })
            let expression = self.replace_lambda_parameter(suffix, binding.value, value)
            let _ = self.stage_binding(expression, callback.return_type, commands, placeholders)
        return [...commands, ...after, finish]

    # With exactly one iteration the suffix after a discarded resume is
    # local to that continuation. Keep its writes and prints after the
    # request, including when the outer handler resumes multiple times.
    fn singleton_range_resume(self, iteration: Node, state: Node, after: list[Node]) -> Option[Node]:
        if (state.kind != 'VariableDeclaration' or state.children.len() == 0 or not self.suspension_value(self.node_kind(state)) or
            not self.tail_capture_quiet(state.children.get(state.children.len() - 1))):
            return None
        let names = iteration.children.get(0).children
        let domain = iteration.children.get(1)
        let block = iteration.children.get(2)
        if (names.len() != 1 or names.get(0).kind != 'IdentifierPattern' or domain.kind != 'RangeExpression' or
            domain.value != '..' or domain.children.len() != 2 or block.children.len() == 0):
            return None
        let lower = domain.children.get(0)
        let upper = domain.children.get(1)
        if (lower.kind != 'IntegerLiteral' or upper.kind != 'IntegerLiteral' or
            lower.value != '0' and not self.positive_loop_count(lower.value) or not self.positive_loop_count(upper.value) or
            int64(upper.value) - int64(lower.value) != 1):
            return None
        let locals: set[string] = {state.value}
        for index in 1..block.children.len():
            let command = block.children.get(index)
            if (self.references_loop_index([command], names.get(0).value) or
                not self.suspension_quiet_statement(command, locals, false)):
                return None
            after.append(command)
        let action = Node(block.kind, block.value, block.token, [block.children.get(0)])
        return Node(iteration.kind, iteration.value, iteration.token, [iteration.children.get(0), domain, action])

    # Enumerate a small literal range, or select the unique integer reached
    # by a single equality guard. A large guarded range needs only one site.
    fn literal_resume_indices(self, repeat_loop: Node) -> list[Node]:
        let loop_names = repeat_loop.children.get(0).children
        let source = repeat_loop.children.get(1)
        let body = repeat_loop.children.get(2).children
        if (loop_names.len() != 1 or loop_names.get(0).kind != 'IdentifierPattern' or body.len() != 1 or
            source.children.len() < 2):
            return []
        let name = loop_names.get(0).value
        let lower = source.children.get(0)
        let upper = source.children.get(1)
        if (lower.kind != 'IntegerLiteral' or upper.kind != 'IntegerLiteral' or
            lower.value != '0' and not self.positive_loop_count(lower.value) or
            not self.positive_loop_count(upper.value) or int64(lower.value) >= int64(upper.value)):
            return []
        if source.kind == 'CallExpression':
            if (not self.inline_range(source) or source.children.len() != 3 or
                source.children.get(2).kind != 'IntegerLiteral' or source.children.get(2).value != '1'):
                return []
        else if source.kind != 'RangeExpression' or source.value != '..' or source.children.len() != 2:
            return []
        let action = body.get(0)
        let selected: list[Node] = []
        if action.kind == 'ConditionalStatement' and action.children.len() == 1:
            let branch = action.children.get(0)
            let condition = branch.children.get(0)
            let guarded = branch.children.get(1).children
            if guarded.len() != 1 or not self.literal_index_test(condition, name):
                return []
            action := guarded.get(0)
            let index = condition.children.get(1)
            if (index.value != '0' and not self.positive_loop_count(index.value) or
                int64(index.value) < int64(lower.value) or int64(index.value) >= int64(upper.value)):
                return []
            selected.append(index)
        else if int64(upper.value) - int64(lower.value) <= 8:
            for index in int64(lower.value)..int64(upper.value):
                selected.append(Node(lower.kind, `{index}`, lower.token, []))
        if (action.kind != 'ResumeExpression' or action.children.len() != 1 or
            action.children.get(0).kind != 'Identifier' or action.children.get(0).value != name):
            return []
        return selected

    # The loop belongs to a partial handler. A discarded resume runs the
    # callback's remaining prints before advancing to the next element.
    # The enclosing return is independent of the discarded callback result.
    fn forwarded_collection_loop(self, callback: Signature, clause: Node, returned: Node) -> list[Node]:
        let original = [returned]
        if callback.body.len() != 3 or clause.children.len() != 4:
            return original
        let binding = callback.body.get(0)
        let echo = callback.body.get(1)
        let completed = callback.body.get(2)
        let iteration = clause.children.get(0)
        let finish = clause.children.get(1)
        if (binding.kind != 'VariableDeclaration' or binding.children.len() == 0 or completed.kind != 'ReturnStatement' or
            completed.children.len() != 1 or completed.children.get(0).kind != 'Identifier' or
            completed.children.get(0).value != binding.value or echo.kind != 'CallExpression' or echo.value != 'print' or
            echo.children.len() != 1 or echo.children.get(0).kind != 'Identifier' or echo.children.get(0).value != binding.value or
            self.signatures.get(qualified(self.scope, 'print')) is Signature or iteration.kind != 'ForStatement' or
            finish.kind != 'ReturnStatement' or finish.children.len() != 1 or finish.children.get(0).kind != 'IntegerLiteral'):
            return original
        let first = binding.children.get(binding.children.len() - 1)
        if (first.kind != 'PerformExpression' or first.children.len() != 1 or
            self.effect_key(first.children.get(0)) != self.effect_key(clause.children.get(2)) or
            self.fold_element(self.node_kind(iteration.children.get(1))) != 'bool'):
            return original
        let block = iteration.children.get(2)
        let body = block.children
        let guard: Option[Node] = None
        if body.len() == 1 and body.get(0).kind == 'ConditionalStatement' and body.get(0).children.len() == 1:
            let branch = body.get(0).children.get(0)
            guard := branch
            body := branch.children.get(1).children
        if body.len() < 2 or body.get(0).kind != 'VariableDeclaration':
            return original
        let item = body.get(0)
        let next = item.children.get(item.children.len() - 1)
        if (next.kind != 'PerformExpression' or next.children.len() != 1 or
            self.effect_key(next.children.get(0)) == self.effect_key(first.children.get(0))):
            return original
        let last = body.len() - 1
        let stopped = body.get(last).kind == 'BreakStatement'
        if stopped or body.get(last).kind == 'ContinueStatement':
            last -= 1
        let action = body.get(last)
        if (action.kind != 'ResumeExpression' or action.children.len() != 1 or action.children.get(0).kind != 'Identifier' or
            action.children.get(0).value != item.value or self.node_kind(item) != self.node_kind(binding)):
            return original
        let commands = [item]
        for index in 1..last:
            let command = body.get(index)
            if (command.kind != 'CallExpression' or command.value != 'print' or command.children.len() != 1 or
                command.children.get(0).kind != 'Identifier'):
                return original
            commands.append(command)
        commands.append(Node(echo.kind, echo.value, echo.token, [action.children.get(0)]))
        if guard is Node:
            let nested = Node('Block', '', guard.token, commands)
            let arm = Node(guard.kind, guard.value, guard.token, [guard.children.get(0), nested])
            commands := [Node('ConditionalStatement', '', guard.token, [arm])]
        let transformed = Node(block.kind, block.value, block.token, commands)
        let parts = [iteration.children.get(0), iteration.children.get(1), transformed]
        let seed = Node('EffectLoopResult', stopped ? '@stop' : '@result', finish.token, finish.children)
        return [seed, Node(iteration.kind, iteration.value, iteration.token, parts), finish]

    fn emit_collection_fold(self, label: string, stage: EffectResumption, collection: string, bindings: list[Node], initial: Node,
                      request: Node, body: list[Node], cleanup: list[Node], guarded: bool) -> Result[None, CodegenError]:
        let element = self.fold_element(collection)
        let ty = self.layouts.llvm_type(stage.returned)
        let kinds = [collection, 'int64', element, stage.returned]
        let delegated = initial.kind == 'EffectLoopResult' and initial.value == '@forward'
        let captured = initial.kind == 'EffectLoopResult' and initial.value == '@capture'
        let tagged = captured or stage.returned == 'string' and request.children.len() == 2
        # A tagged string fold saves both the operation input and the
        # next UTF-8 boundary. Use the same indices for save and resume.
        let input_slot = kinds.len()
        if tagged:
            kinds.append('string')
        let supplied_slot = kinds.len()
        if delegated:
            kinds.append('int32')
        let byte_slot = kinds.len()
        if collection == 'string':
            kinds.append('int64')
        let shape = self.effect_storage_type(kinds)
        let walker = self.suspension_emitter(None)
        walker.returns := stage.returned
        let position = walker.entry_slot('i64')
        walker.lines.append(`    store i64 %cursor, ptr {position}`)
        walker.lines.append('    br label %test')
        walker.lines.append('test:')
        let index = walker.output(`load i64, ptr {position}`)
        let fixed = array_parts(collection)
        let more = ''
        let character = ''
        let after = ''
        if collection == 'string':
            # The public index counts scalars; the runtime cursor counts
            # UTF-8 bytes. Each branch must start from the same boundary.
            character := walker.entry_slot('i32')
            after := walker.output(`call i64 @sigil_string_next_scalar(ptr %items, i64 %bytes, ptr {character})`)
            more := walker.output(`icmp ne i64 {after}, 0`)
        else:
            let length = fixed.len() == 2 ? fixed.get(1) : (variadic_tuple_element(collection) != '' ?
                walker.list_length('%items') : walker.collection_length(Operand { kind: collection, value: '%items' }))
            more := walker.output(`icmp ult i64 {index}, {length}`)
        walker.lines.append(`    br i1 {more}, label %load_item, label %done`)
        walker.lines.append('done:')
        if initial.kind == 'EffectLoopResult' and initial.value == '@finish':
            if try walker.block(initial.children.get(0).children, scoped=true):
                return Err(unsupported(initial))
        if try walker.block(cleanup, scoped=true):
            return Err(unsupported(request))
        let finished = walker.retain(Operand { kind: stage.returned, value: '%total' })
        walker.lines.append(`    ret {ty} {finished}`)
        walker.lines.append('load_item:')
        let item = Operand { kind: element, value: '', owned: self.needs_storage(element) }
        if collection == 'string':
            item := Operand { ...item, value: walker.output(`load i32, ptr {character}`) }
        else if fixed.len() == 2:
            # Array element loads borrow directly from storage. Keep a
            # separate reference in case the handler overwrites that slot.
            let owner = Operand { kind: collection, value: '%items' }
            item := Operand { ...item, value: walker.retain(walker.read_array_element(owner, index, element)) }
        else:
            let storage = walker.entry_slot(self.layouts.element_storage_type(element))
            let access = set_element(collection) != '' ? 'sigil_set_get' : list_access_name(element, 'get')
            let _ = walker.output(`call i8 @{access}(ptr %items, i64 {index}, ptr {storage})`)
            item := Operand { ...item, value: walker.load_element(storage, element) }
        let next = walker.output(`add i64 {index}, 1`)
        let supplied = ''
        if delegated:
            let capture = initial.children.get(0)
            let slot = walker.entry_slot(self.layouts.payload_type(element))
            walker.lines.append(`    store {self.layouts.payload_type(element)} {item.value}, ptr {slot}`)
            walker.values.set(bindings.get(0).value, StorageSlot { kind: element, address: slot })
            if capture.children.len() == 3:
                let guard = try walker.expression(capture.children.get(2))
                walker.lines.append(`    br i1 {guard.value}, label %request, label %skip`)
                walker.lines.append('skip:')
                if try walker.block(capture.children.get(1).children, scoped=true):
                    return Err(unsupported(capture))
                walker.release(item)
                walker.lines.append(`    store i64 {next}, ptr {position}`)
                walker.lines.append('    br label %test')
                walker.lines.append('request:')
            let input = capture.children.get(0)
            let evaluated = try walker.convert(try walker.expression(input), 'int32', input)
            supplied := evaluated.value
        if guarded:
            walker.lines.append(`    store i64 {next}, ptr {position}`)
            walker.lines.append(`    br i1 {item.value}, label %request, label %skip`)
            walker.lines.append('skip:')
            if initial.kind == 'EffectLoopResult' and initial.children.len() > 1 and initial.value != '@finish':
                let skipped = initial.children.get(0)
                if try walker.block(skipped.children, scoped=true):
                    return Err(unsupported(skipped))
            walker.lines.append('    br label %test')
            walker.lines.append('request:')
        let frame = walker.entry_slot(shape)
        walker.save_suspension_value(frame, shape, 0, Operand { kind: collection, value: '%items' })
        walker.save_suspension_value(frame, shape, 1, Operand { kind: 'int64', value: index })
        walker.save_suspension_value(frame, shape, 2, item)
        walker.save_suspension_value(frame, shape, 3, Operand { kind: stage.returned, value: '%total' })
        if collection == 'string':
            walker.save_suspension_value(frame, shape, byte_slot, Operand { kind: 'int64', value: after })
        let used = walker.entry_slot('i1')
        walker.lines.append(`    store i1 false, ptr {used}`)
        let actual = EffectResumption { ...stage, frame: frame, original_used: used }
        let payload = 'null'
        if tagged:
            walker.save_suspension_value(frame, shape, input_slot, Operand { kind: 'string', value: '%input' })
            if not captured:
                payload := walker.entry_slot('ptr')
                walker.lines.append(`    store ptr %input, ptr {payload}`)
        if delegated:
            walker.save_suspension_value(frame, shape, supplied_slot, Operand { kind: 'int32', value: supplied })
            if request.children.len() == 2:
                payload := walker.entry_slot('i32')
                walker.lines.append(`    store i32 {supplied}, ptr {payload}`)
        if initial.kind == 'EffectLoopResult' and initial.value == '@scalar':
            payload := walker.entry_slot('i32')
            walker.lines.append(`    store i32 {item.value}, ptr {payload}`)
        let held = walker.managed_slots.len()
        if variadic_tuple_element(collection) != '' and request.children.len() == 2:
            let address = walker.entry_slot(walker.layouts.payload_type(item.kind))
            walker.lines.append(`    store {walker.layouts.payload_type(item.kind)} {item.value}, ptr {address}`)
            walker.values.set(bindings.get(0).value, StorageSlot { kind: item.kind, address: address })
            let value = walker.hold_argument(try walker.expression(request.children.get(0)))
            payload := walker.entry_slot('ptr')
            walker.lines.append(`    store ptr {value.value}, ptr {payload}`)
        let args = walker.split_clause_arguments(actual, '%environment', payload, true)
        let result = walker.output(`call {ty} @{label}.clause({', '.join(args)})`)
        walker.release_temporaries(held)
        if cleanup.len() != 0:
            let consumed = walker.output(`load i1, ptr {used}`)
            walker.lines.append(`    br i1 {consumed}, label %finish, label %discard`)
            walker.lines.append('discard:')
            if try walker.block(cleanup, scoped=true):
                return Err(unsupported(request))
            walker.lines.append('    br label %finish')
            walker.lines.append('finish:')
        walker.release(item)
        walker.lines.append(`    ret {ty} {result}`)
        let offset = tagged ? ', ptr %input' : ''
        if collection == 'string':
            offset := `{offset}, i64 %bytes`
        let signature = `ptr %items, i64 %cursor, {ty} %total, ptr %handlers, ptr %signal, ptr %environment{offset}`
        let header = `internal {ty} @{label}.walk({signature})`
        self.native_declarations.set(`@{label}.walk`, '\n'.join(walker.defined_function(header, walker.lines)))

        # Several guards can match a single loaded item. Resume with the
        # same frame until the final clause advances the collection cursor.
        let active = stage
        let commands = body
        let pending = request
        if initial.kind == 'EffectLoopResult' and initial.children.len() > 2:
            for index in 1..(initial.children.len() - 1):
                let following = initial.children.get(index).children
                let binding = following.get(0)
                let next_request = binding.children.get(binding.children.len() - 1)
                let next_stage = EffectResumption { ...stage, callback: `{stage.callback}.next.{index}` }
                try self.emit_guard_transition(label, active, next_stage, commands, pending)
                active := next_stage
                commands := following
                pending := next_request
        let continuation = self.suspension_emitter(None)
        continuation.returns := stage.returned
        continuation.effect_returns := true
        continuation.effect_handlers := '%handlers'
        continuation.effect_signal := '%signal'
        continuation.replaced_perform := pending.token
        continuation.performed_value := stage.argument
        let list_address = continuation.output(`getelementptr inbounds {shape}, ptr %frame, i32 0, i32 0`)
        let items = continuation.output(`load ptr, ptr {list_address}`)
        let cursor_address = continuation.output(`getelementptr inbounds {shape}, ptr %frame, i32 0, i32 1`)
        let cursor = continuation.output(`load i64, ptr {cursor_address}`)
        continuation.bind_suspension_values('%frame', shape, kinds, bindings, offset=3 - bindings.len())
        continuation.bind_suspension_values('%frame', shape, kinds, [initial], offset=3)
        if tagged:
            let binding = captured ? initial.children.get(0) : request.children.get(0)
            continuation.bind_suspension_values('%frame', shape, kinds, [binding], offset=input_slot)
        if delegated:
            continuation.bind_suspension_values('%frame', shape, kinds, [initial.children.get(0)], offset=supplied_slot)
        if initial.kind == 'EffectLoopResult' and initial.value == '@scalar':
            let labels = LoopLabels { entry: 'advance', exit: 'stop', scope_start: continuation.managed_slots.len(),
                                      task_scope_depth: continuation.task_scopes.len() }
            continuation.loops.append(labels)
            let exits = try continuation.block(commands, scoped=true)
            let _ = continuation.loops.pop()
            if not exits:
                continuation.lines.append('    br label %advance')
            continuation.lines.append('stop:')
            let result = continuation.values.get(initial.value)
            if result is not StorageSlot:
                return Err(unsupported(initial))
            try continuation.emit_return_value(continuation.load_slot(result, result.kind))
            continuation.lines.append('advance:')
        else if try continuation.block(commands, scoped=false):
            return Err(unsupported(request))
        if initial.kind == 'EffectLoopResult' and initial.value == '@after':
            if try continuation.block(initial.children.get(0).children, scoped=true):
                return Err(unsupported(initial))
        let slot = continuation.values.get(initial.value)
        if slot is not StorageSlot:
            return Err(unsupported(initial))
        let total = continuation.load_slot(slot, slot.kind)
        # The walker compares indices as unsigned. A break must select
        # its normal exit even if the handler grew the list meanwhile.
        let stopped = initial.kind == 'EffectLoopResult' and initial.value == '@stop'
        let following = stopped ? '-1' : continuation.output(`add i64 {cursor}, 1`)
        let suffix = ''
        if tagged:
            let held = continuation.output(`getelementptr inbounds {shape}, ptr %frame, i32 0, i32 {input_slot}`)
            let input = continuation.output(`load ptr, ptr {held}`)
            suffix := `, ptr {input}`
        if collection == 'string':
            let address = continuation.output(`getelementptr inbounds {shape}, ptr %frame, i32 0, i32 {byte_slot}`)
            let following_byte = continuation.output(`load i64, ptr {address}`)
            suffix := `{suffix}, i64 {following_byte}`
        let state = `ptr {items}, i64 {following}, {ty} {total.value}, ptr %handlers, ptr %signal, ptr %environment{suffix}`
        let answer = continuation.output(`call {ty} @{label}.walk({state})`)
        try continuation.check_effect_abort()
        try continuation.emit_return_value(Operand { kind: stage.returned, value: answer, owned: self.needs_storage(stage.returned) })
        let argument = self.layouts.payload_type(stage.argument)
        let callback = `internal {ty} {active.callback}({argument} %answer, ptr %handlers, ptr %signal, ptr %frame, ptr %environment)`
        self.native_declarations.set(active.callback, '\n'.join(continuation.defined_function(callback, continuation.lines)))
        return Ok(None)

    fn emit_guard_transition(self, label: string, stage: EffectResumption, following: EffectResumption,
                             commands: list[Node], request: Node) -> Result[None, CodegenError]:
        let emitter = self.suspension_emitter(None)
        emitter.returns := stage.returned
        emitter.effect_returns := true
        emitter.effect_handlers := '%handlers'
        emitter.effect_signal := '%signal'
        emitter.replaced_perform := request.token
        emitter.performed_value := stage.argument
        if try emitter.block(commands, scoped=true):
            return Err(unsupported(request))
        let used = emitter.entry_slot('i1')
        emitter.lines.append(`    store i1 false, ptr {used}`)
        let next = EffectResumption { ...following, original_used: used }
        let args = emitter.split_clause_arguments(next, '%environment', 'null', true)
        let ty = self.layouts.llvm_type(stage.returned)
        let value = emitter.output(`call {ty} @{label}.clause({', '.join(args)})`)
        try emitter.check_effect_abort()
        try emitter.emit_return_value(Operand { kind: stage.returned, value: value })
        let argument = self.layouts.payload_type(stage.argument)
        let header = `internal {ty} {stage.callback}({argument} %answer, ptr %handlers, ptr %signal, ptr %frame, ptr %environment)`
        self.native_declarations.set(stage.callback, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(None)

    # Within a bool iteration the guard reads the captured item, not a
    # second lookup of the possibly mutated list. Isolate each declaration
    # in its own callback so branch-local managed values never alias by name.
    fn grouped_clause_loop(self, clause: Node, first: Node) -> list[Node]:
        let count = clause.children.len() - 2
        if count not in [2, 3] or self.signatures.get(qualified(self.scope, 'print')) is Signature:
            return []
        let iteration = clause.children.get(count - 2)
        let finish = clause.children.get(count - 1)
        if (iteration.kind != 'ForStatement' or iteration.children.len() != 3 or
            self.fold_element(self.node_kind(iteration.children.get(1))) != 'bool' or
            finish.kind != 'ReturnStatement' or finish.children.len() != 1 or finish.children.get(0).kind != 'IntegerLiteral'):
            return []
        let bindings = iteration.children.get(0).children
        if bindings.len() != 1 or bindings.get(0).kind != 'IdentifierPattern':
            return []
        let flag = bindings.get(0).value
        let outer = clause.children.get(0)
        if count == 3 and (outer.kind != 'VariableDeclaration' or outer.children.len() == 0 or
                          outer.value == flag or outer.children.get(outer.children.len() - 1).kind != 'StringLiteral'):
            return []
        let branches: list[Node] = []
        let missed: list[Node] = []
        let block = iteration.children.get(2)
        let operation = ''
        let stop = ''
        for step in block.children:
            if step.kind == 'CallExpression' and step.value == 'print' and step.children.len() == 1 and branches.len() > 0:
                let value = step.children.get(0)
                if count == 3 and value.kind == 'Identifier' and value.value == outer.value:
                    value := outer.children.get(outer.children.len() - 1)
                if value.kind != 'StringLiteral':
                    return []
                let echo = Node(step.kind, step.value, step.token, [value])
                missed.append(echo)
                if stop == '':
                    branches.get(branches.len() - 1).children.append(echo)
                continue
            if stop != '' or missed.len() > 0 or step.kind != 'ConditionalStatement' or step.children.len() != 1:
                return []
            let arm = step.children.get(0)
            let guard = arm.children.get(0)
            if guard.kind != 'Identifier' or guard.value != flag:
                return []
            let body = arm.children.get(1).children
            if body.len() == 1 and body.get(0).kind in ['ContinueStatement', 'BreakStatement']:
                stop := body.get(0).kind
                continue
            if body.len() < 3 or body.get(0).kind != 'VariableDeclaration' or body.get(0).children.len() == 0:
                return []
            let binding = body.get(0)
            let parts: list[Node] = [...binding.children]
            let call = parts.get(parts.len() - 1)
            let request = call.kind == 'CallExpression' ? self.forwarded_request(call) : call
            if request is not Node or request.kind != 'PerformExpression' or request.children.len() != 1:
                return []
            let name = self.effect_key(request.children.get(0))
            if (name == self.effect_key(first.children.get(0)) or operation != '' and name != operation or
                self.node_kind(request) != self.node_kind(binding)):
                return []
            operation := name
            parts.set(parts.len() - 1, request)
            let commands = [Node(binding.kind, binding.value, binding.token, parts)]
            for index in 1..(body.len() - 1):
                let echo = body.get(index)
                if (echo.kind != 'CallExpression' or echo.value != 'print' or echo.children.len() != 1 or
                    echo.children.get(0).kind != 'Identifier' or echo.children.get(0).value != binding.value):
                    return []
                commands.append(echo)
            # A literal answer to an identity continuation has no effects.
            let last = body.get(body.len() - 1)
            if (last.kind != 'ResumeExpression' or last.children.len() != 1 or
                not self.stage_literal(last.children.get(0), {}) or self.node_kind(last.children.get(0)) != self.node_kind(first)):
                return []
            branches.append(Node('Block', '', arm.token, commands))
        if branches.len() == 0:
            return []
        let skipped = Node('Block', '', block.token, missed)
        let stages = [skipped]
        for index in 1..branches.len():
            stages.append(branches.get(index))
        stages.append(finish.children.get(0))
        let seed = Node('EffectLoopResult', stop == 'BreakStatement' ? '@stop' : '@result', finish.token, stages)
        let guard = Node('Identifier', flag, bindings.get(0).token, [])
        let arm = Node('IfStatement', '', block.token, [guard, branches.get(0)])
        let check = Node('ConditionalStatement', '', block.token, [arm])
        let body = Node('Block', '', block.token, [check])
        let parts = [iteration.children.get(0), iteration.children.get(1), body]
        return [seed, Node(iteration.kind, iteration.value, iteration.token, parts), finish]

    # A string visitor can return a fixed scalar after a break or natural
    # exhaustion. Its snapshot keeps both the byte cursor and scalar index.
    fn scalar_cursor_loop(self, statements: list[Node]) -> list[Node]:
        if statements.len() != 2:
            return statements
        let iteration = statements.get(0)
        let finish = statements.get(1)
        if (iteration.kind != 'ForStatement' or iteration.children.len() != 3 or
            self.node_kind(iteration.children.get(1)) != 'string' or finish.kind != 'ReturnStatement' or
            finish.children.len() != 1 or finish.children.get(0).kind != 'IntegerLiteral'):
            return statements
        let block = iteration.children.get(2).children
        if block.len() < 2 or block.get(0).kind != 'VariableDeclaration' or block.get(0).children.len() == 0:
            return statements
        let declaration = block.get(0)
        let request = declaration.children.get(declaration.children.len() - 1)
        if request.kind != 'PerformExpression' or request.children.len() != 2:
            return statements
        return [Node('EffectLoopResult', '@scalar', finish.token, finish.children), iteration, finish]

    # A resume in a handler loop invokes the callback up to its next
    # request. The inner answer is computed once, before dispatch. Keep it
    # beside the item so every outer answer sees the same checked operand.
    fn forward_item_request(self, iteration: Node, finish: Node, binding: Node, suffix: Node,
                            request: Node, placeholders: list[string]) -> list[Node]:
        let names = iteration.children.get(0).children
        let source = iteration.children.get(1)
        let block = iteration.children.get(2)
        if (names.len() != 1 or names.get(0).kind != 'IdentifierPattern' or source.kind != 'Identifier' or
            self.fold_element(self.node_kind(source)) not in ['int32', 'string'] or
            self.node_kind(binding) != 'int32' or self.node_kind(suffix) != 'int32' or
            self.node_kind(request) != 'int32' or request.children.len() > 2 or
            finish.children.get(0).kind != 'IntegerLiteral' or block.children.len() == 0):
            return []
        let item = names.get(0).value
        let action = block.children.get(0)
        let guard: list[Node] = []
        if action.kind == 'ConditionalStatement' and action.children.len() == 1:
            let arm = action.children.get(0)
            let condition = arm.children.get(0)
            let branch = arm.children.get(1).children
            if (condition.kind != 'LogicalExpression' or condition.token.value not in ['==', '!='] or
                condition.children.get(0).kind != 'Identifier' or
                condition.children.get(0).value != item or condition.children.get(1).kind not in ['StringLiteral', 'IntegerLiteral'] or
                self.node_kind(condition) != 'bool' or branch.len() != 1):
                return []
            guard.append(condition)
            action := branch.get(0)
        if action.kind != 'ResumeExpression' or action.children.len() != 1:
            return []
        let answer = action.children.get(0)
        let leaf = answer
        if answer.kind == 'CastExpression' and answer.children.len() == 1:
            let size = answer.children.get(0)
            if (size.kind != 'CallExpression' or size.value != 'len' or size.children.len() != 1 or
                self.signatures.get(qualified(self.scope, 'len')) is Signature):
                return []
            leaf := size.children.get(0)
        if (leaf.kind != 'IntegerLiteral' and (leaf.kind != 'Identifier' or leaf.value != item)):
            return []
        let trailing: list[Node] = []
        for index in 1..block.children.len():
            let echo = block.children.get(index)
            if (echo.kind != 'CallExpression' or echo.value != 'print' or echo.children.len() != 1 or
                echo.children.get(0).kind != 'Identifier' or echo.children.get(0).value != item or
                self.signatures.get(qualified(self.scope, 'print')) is Signature):
                return []
            trailing.append(echo)
        let prepared: list[Node] = []
        let input = self.stage_binding(answer, 'int32', prepared, placeholders)
        let commands: list[Node] = []
        let resumed = self.stage_binding(request, 'int32', commands, placeholders)
        if suffix.kind == 'BinaryExpression':
            let checked = Node(suffix.kind, suffix.value, suffix.token, [input, resumed])
            let _ = self.stage_binding(checked, 'int32', commands, placeholders)
        let after = Node('Block', '', block.token, trailing)
        let capture = Node('EffectLoopInput', input.value, answer.token, [answer, after, ...guard])
        let seed = Node('EffectLoopResult', '@forward', finish.token, [capture, finish.children.get(0)])
        let body = Node(block.kind, block.value, block.token, [...commands, ...trailing])
        let looped = Node(iteration.kind, iteration.value, iteration.token, [iteration.children.get(0), source, body])
        return [seed, looped, finish]

    # A template fold snapshots the current string and the current item.
    # Only immutable record projections and tuple bindings can precede the
    # request without extra storage. The suffix still runs for every answer.
    fn template_item_request(self, body: list[Node], item: string, element: string, total: string) -> Option[Node]:
        if body.len() == 0:
            return None
        let position: int64 = 0
        let first = body.get(0)
        if first.kind == 'DestructuringDeclaration':
            if (first.children.len() != 2 or first.children.get(0).kind != 'Identifier' or first.children.get(0).value != item or
                first.children.get(1).kind != 'TuplePattern' or not fixed_tuple_kind(element) or body.len() < 3):
                return None
            position := 1
        let statement = body.get(position)
        if (statement.kind == 'VariableDeclaration' and position + 2 == body.len() and statement.children.len() > 0):
            let request = statement.children.get(statement.children.len() - 1)
            let assignment = body.get(position + 1)
            if (request.kind != 'PerformExpression' or assignment.kind != 'AssignmentExpression' or
                assignment.children.get(0).kind != 'Identifier' or assignment.children.get(0).value != total or
                not self.suspension_input_call(assignment.children.get(1))):
                return None
            return request
        if (statement.kind != 'AssignmentExpression' or statement.children.get(0).kind != 'Identifier' or
            statement.children.get(0).value != total or statement.children.get(1).kind != 'StringTemplate'):
            return None
        for index in (position + 1)..body.len():
            let echo = body.get(index)
            if echo.kind != 'CallExpression' or echo.value != 'print' or echo.children.len() != 1:
                return None
        for part in statement.children.get(1).children:
            if part.kind == 'PerformExpression':
                return part
            if part.kind == 'TemplateText' or part.kind == 'Identifier' and part.value == total:
                continue
            let projection = part.kind == 'BinaryExpression' ? part.children.get(0) : part
            if (projection.kind != 'ClassMemberAccess' or projection.value != item or projection.children.len() != 1 or
                projection.children.get(0).kind != 'ClassMemberAccess' or self.layouts.record_layout(element) is not LoweredRecord):
                return None
            if part.kind == 'BinaryExpression':
                let value = part.children.get(1)
                return value.kind == 'PerformExpression' ? value : None
        return None

    fn handle_template_fold(self, node: Node, clause: Node, routine: Signature, operation: Signature,
                            operation_key: string, statements: list[Node], cleanup: list[Node]) -> Result[Operand, CodegenError]:
        let count = statements.len()
        let subject = node.children.get(0)
        let initial = statements.get(count - 3)
        let iteration = statements.get(count - 2)
        let returned = statements.get(count - 1)
        let source = iteration.children.get(1)
        let collection = self.node_kind(source)
        let bindings = iteration.children.get(0).children
        let element = self.fold_element(collection)
        if (source.kind != 'Identifier' or (list_element(collection) == '' and set_element(collection) == '' and collection != 'string') or
            bindings.len() != 1 or
            bindings.get(0).kind != 'IdentifierPattern' or bindings.get(0).value == initial.value or
            initial.kind != 'VariableDeclaration' or self.node_kind(initial) != 'string' or initial.children.len() == 0 or
            returned.kind != 'ReturnStatement' or returned.children.len() != 1 or returned.children.get(0).kind != 'Identifier' or
            returned.children.get(0).value != initial.value or routine.measure_group != '' or routine.asynchronous or
            routine.parameters.len() != subject.children.len() or operation.parameter_types.len() > 1 or
            self.count_effect_requests(statements, operation_key) != 1):
            return Err(unsupported(clause))
        let seed = initial.children.get(initial.children.len() - 1)
        if seed.kind not in ['StringLiteral', 'StringTemplate'] or not self.stage_literal(seed, {}):
            return Err(unsupported(initial))
        let body = iteration.children.get(2).children
        let request = self.template_item_request(body, bindings.get(0).value, element, initial.value)
        if (request is not Node or request.children.len() != operation.parameter_types.len() + 1 or
            self.effect_key(request.children.get(request.children.len() - 1)) != operation_key):
            return Err(unsupported(iteration))
        let start = self.managed_slots.len()
        let arguments = try self.call_arguments(subject, routine, self.scope, symbol(self.scope, routine.name))
        let input = ''
        if operation.parameter_types.len() == 1:
            let name = request.children.get(0)
            let position = routine.parameter_index(name.value)
            if (name.kind != 'Identifier' or position < 0 or operation.parameter_types.get(0) != 'string' or
                routine.parameter_types.get(position) != 'string' or name.value == bindings.get(0).value or name.value == initial.value):
                return Err(unsupported(name))
            input := `, ptr {arguments.get(position).value}`
        if collection == 'string':
            input := `{input}, i64 0`
        let items = Operand { kind: collection, value: '' }
        if count == 3:
            let position = routine.parameter_index(source.value)
            if position < 0 or routine.parameter_types.get(position) != collection:
                return Err(unsupported(source))
            items := arguments.get(position)
        else:
            let declaration = statements.get(0)
            if (declaration.kind != 'VariableDeclaration' or declaration.value != source.value or declaration.children.len() == 0):
                return Err(unsupported(declaration))
            let value = declaration.children.get(declaration.children.len() - 1)
            if value.kind not in ['ListLiteral', 'SetLiteral', 'StringLiteral']:
                return Err(unsupported(value))
            for member in value.children:
                # Creating a closure captures its environment. It does not
                # execute the closure's body until the resumed suffix.
                if member.kind != 'LambdaExpression' and not self.suspension_input_call(member):
                    return Err(unsupported(member))
            let outside = self.values
            self.values := {}
            for index in 0..arguments.len():
                let held = arguments.get(index)
                self.bind(routine.parameters.get(index).value, Operand { ...held, owned: false })
            let list_value = self.expression(value)
            self.values := outside
            items := self.hold_argument(try list_value)
        let value = self.hold_argument(try self.expression(seed))
        let name = encoding.hex(encoding.utf8(self.scope))
        let label = `.sigil.effect.loop.template.{name}.{node.token.line}.{node.token.column}.{self.next_label()}`
        let previous = self.effect_signal
        if previous == 'null':
            self.effect_signal := self.entry_slot('ptr')
            self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        let context = try self.clause_environment(clause, self.effect_handlers)
        let stage = EffectResumption { callback: `@{label}.resume`, returned: 'string', argument: operation.return_type,
            handlers: '%handlers', signal: '%signal', frame: '%frame', original_used: '%used' }
        let _ = try self.emit_split_clause(label, clause, stage, self.effect_handlers, operation, 'null',
                                           environment=context, define_only=true)
        try self.emit_collection_fold(label, stage, collection, bindings, initial, request, body, cleanup, false)
        let args = `ptr {items.value}, i64 0, ptr {value.value}, ptr {self.effect_handlers}, ptr {self.effect_signal}, ptr {context}{input}`
        let result = self.output(`call ptr @{label}.walk({args})`)
        try self.check_effect_abort()
        self.release_temporaries(start)
        self.effect_signal := previous
        return Ok(Operand { kind: 'string', value: result, owned: true })

    # A prefix counter can also be read after the handle. Reuse the
    # private-counter lowering only for a statically known final value.
    # Recreate both bindings after the last request, on each resumed path.
    fn shared_range_suffix(self, commands: list[Node], routine: Signature, subject: Node, placeholders: list[string]) -> list[Node]:
        let counter = commands.get(0)
        let binding = commands.get(1)
        if (counter.kind != 'VariableDeclaration' or counter.children.len() == 0 or self.node_kind(counter) != 'int32' or
            binding.kind != 'VariableDeclaration' or binding.children.len() == 0 or self.node_kind(binding) != 'int32' or
            routine.return_type != 'int32' or routine.parameter_index(counter.value) >= 0):
            return commands
        let inner = binding.children.get(binding.children.len() - 1)
        if inner.kind != 'HandleExpression' or inner.children.len() != 2:
            return commands
        let clause = inner.children.get(1)
        if clause.children.len() != 4 or clause.children.get(3).children.len() != 0:
            return commands
        let iteration = clause.children.get(0)
        let complete = clause.children.get(1)
        if (iteration.kind != 'LoopStatement' or iteration.children.len() != 2 or
            iteration.children.get(0).children.len() != 1 or complete.kind != 'ReturnStatement' or
            complete.children.len() != 1 or complete.children.get(0).kind != 'Identifier' or
            complete.children.get(0).value != counter.value):
            return commands
        let counted = self.counter_range(counter, iteration)
        if counted is not Node or self.literal_resume_indices(counted).len() == 0:
            return commands
        let limit = counted.children.get(1).children.get(1)
        let finish = Node(complete.kind, complete.value, complete.token, [limit])
        let actions = [counter, iteration, finish, clause.children.get(2), clause.children.get(3)]
        let selected = Node(clause.kind, clause.value, clause.token, actions)
        let nested = Node(inner.kind, inner.value, inner.token, [inner.children.get(0), selected])
        let returned = Node(complete.kind, complete.value, complete.token, [nested])
        let executed = self.terminal_handler_body([returned], routine, subject, placeholders=placeholders)
        if executed.len() < 2 or executed.get(executed.len() - 1).kind != 'ReturnStatement':
            return commands
        let _ = executed.pop()
        for saved in [counter, binding]:
            let parts: list[Node] = [...saved.children]
            parts.set(parts.len() - 1, limit)
            executed.append(Node(saved.kind, saved.value, saved.token, parts))
        for index in 2..commands.len():
            executed.append(commands.get(index))
        return executed
