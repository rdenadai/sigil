    fn resumable_iterator_body(self, routine: Signature) -> bool:
        if routine.parameter_types.len() != 1 or routine.body.len() != 3:
            return false
        let iteration = routine.body.get(1)
        if iteration.kind != 'ForStatement' or iteration.children.len() != 3:
            return false
        let source = iteration.children.get(1)
        if source.kind == 'Identifier':
            return iterator_element(self.node_kind(source)) != ''
        return (source.kind == 'CallExpression' and source.value == 'iter' and source.children.len() == 1 and
                iterator_element(self.node_kind(source)) != '' and self.signatures.get(qualified(self.scope, 'iter')) is None)

    # Iterator state is shared. A resumed copy owns its accumulator and the
    # item already pulled, but must pull the next item from the same cursor.
    # A list/array fold has different semantics and uses a per-frame index.
    fn handle_iterator_request(self, node: Node, clause: Node, kind: string,
                               owner: Option[Signature] = None, forwarded: Option[list[Node]] = None) -> Result[Operand, CodegenError]:
        let subject = node.children.get(0)
        let members = sum_parts(kind)
        let reducing = owner is Signature or subject.value == 'reduce'
        let expected = reducing ? 'int32' : 'none'
        if members.len() != 2 or members.get(0) != expected or members.get(1) != PIPELINE_ERROR_KIND:
            return Err(unsupported(clause))
        let reference = clause.children.get(clause.children.len() - 2)
        let operation = try self.effect_operation(reference)
        if operation.return_type != 'int32':
            return Err(unsupported(clause))
        for parameter in operation.parameter_types:
            if not self.suspension_type(parameter):
                return Err(unsupported(clause))
        let names: list[string] = []
        let commands: list[Node] = []
        let seed = subject
        let element = 'int32'
        if subject.children.len() == 0:
            return Err(unsupported(subject))
        let domain = subject.children.get(0)
        if forwarded is list[Node]:
            domain := forwarded.get(0)
            seed := forwarded.get(1)
            names := ['@result', forwarded.get(2).value]
            commands := [forwarded.get(3)]
        else if owner is Signature:
            if (owner.body.len() != 3 or owner.parameters.len() != 1 or owner.measure_group != '' or
                owner.generics.names.len() != 0 or owner.asynchronous or subject.children.len() != 1):
                return Err(unsupported(subject))
            let first = owner.body.get(0)
            let iteration = owner.body.get(1)
            let last = owner.body.get(2)
            if (first.kind != 'VariableDeclaration' or self.node_kind(first) != 'int32' or first.children.len() == 0 or
                iteration.kind != 'ForStatement' or iteration.children.len() != 3 or iteration.children.get(0).children.len() != 1 or
                last.kind != 'ReturnStatement' or last.children.len() != 1):
                return Err(unsupported(subject))
            let source = iteration.children.get(1)
            element := iterator_element(self.node_kind(source))
            let supplied = source.kind == 'CallExpression' ? source.children.get(0) : source
            if (supplied.kind != 'Identifier' or supplied.value != owner.parameters.get(0).value or
                not self.suspension_type(element) or self.layouts.object_layout(owner.parameter_types.get(0)) is LoweredClass):
                return Err(unsupported(subject))
            let result = last.children.get(0)
            let binding = iteration.children.get(0).children.get(0)
            seed := first.children.get(first.children.len() - 1)
            if (result.kind != 'CallExpression' or result.value != 'Ok' or result.children.len() != 1 or
                result.children.get(0).kind != 'Identifier' or result.children.get(0).value != first.value or
                seed.kind != 'IntegerLiteral' or binding.kind != 'IdentifierPattern' or first.value == binding.value):
                return Err(unsupported(subject))
            names := [first.value, binding.value]
            commands := iteration.children.get(2).children
        else:
            let count: int64 = reducing ? 3 : 2
            if subject.children.len() != count or self.signatures.get(qualified(self.scope, subject.value)) is Signature:
                return Err(unsupported(subject))
            let supplied = subject.children.get(count - 1)
            if supplied.kind != 'Identifier' or self.local_or_global(supplied.value) is StorageSlot:
                return Err(unsupported(supplied))
            let callback = self.signatures.get(qualified(self.scope, supplied.value))
            if (callback is not Signature or callback.parameters.len() != count - 1 or callback.asynchronous or
                callback.module_name != self.scope or callback.measure_group != '' or callback.generics.names.len() != 0 or
                callback.return_type != expected or self.has_precondition(callback)):
                return Err(unsupported(supplied))
            for index in 0..callback.parameters.len():
                if callback.parameter_types.get(index) != 'int32':
                    return Err(unsupported(supplied))
                names.append(callback.parameters.get(index).value)
            commands := callback.body
            if reducing:
                seed := subject.children.get(1)
        let normalized = self.inline_literal_answers(node, clause, commands)
        let action = self.effect_key(reference)
        if self.count_effect_requests(normalized, action) != 1:
            return Err(unsupported(clause))
        let prefix: list[Node] = []
        let resume_body: list[Node] = []
        let alternate: list[Node] = []
        let condition: Option[Node] = None
        for index in 0..normalized.len():
            let current = normalized.get(index)
            if self.count_effect_requests([current], action) == 0:
                if current.kind != 'CallExpression' or current.value != 'print' or not self.suspension_input_call(current):
                    return Err(unsupported(current))
                prefix.append(current)
                continue
            if current.kind == 'ConditionalStatement' and current.children.len() in [1, 2]:
                let branch = current.children.get(0)
                if not self.tail_capture_quiet(branch.children.get(0)):
                    return Err(unsupported(branch))
                condition := branch.children.get(0)
                resume_body := branch.children.get(1).children
                if current.children.len() == 2:
                    if current.children.get(1).kind != 'ElseStatement' or index + 1 != normalized.len():
                        return Err(unsupported(current))
                    alternate := current.children.get(1).children
                else:
                    for tail in (index + 1)..normalized.len():
                        alternate.append(normalized.get(tail))
            else:
                for tail in index..normalized.len():
                    resume_body.append(normalized.get(tail))
            break
        if resume_body.len() == 0:
            return Err(unsupported(clause))
        let first = resume_body.get(0)
        let value = first
        if first.kind in ['VariableDeclaration', 'ReturnStatement'] and first.children.len() != 0:
            value := first.children.get(first.children.len() - 1)
        let request = self.first_effect_suspension(value, {names.get(0), names.get(names.len() - 1)})
        if (request is not Node or request.children.len() != operation.parameter_types.len() + 1 or
            self.effect_key(request.children.get(request.children.len() - 1)) != action):
            return Err(unsupported(first))
        let start = self.managed_slots.len()
        let cursor = self.hold_argument(try self.source_iterator(domain, element))
        let total = '0'
        if reducing:
            let initial = try self.convert(try self.expression(seed), 'int32', seed)
            total := initial.value
        let name = encoding.hex(encoding.utf8(self.scope))
        let label = `.sigil.effect.iterator.{name}.{node.token.line}.{node.token.column}.{self.next_label()}`
        let previous = self.effect_signal
        if previous == 'null':
            self.effect_signal := self.entry_slot('ptr')
            self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        let context = try self.clause_environment(clause, self.effect_handlers)
        let stage = EffectResumption { callback: `@{label}.resume`, returned: kind, argument: operation.return_type,
            handlers: '%handlers', signal: '%signal', frame: '%frame', original_used: '%used' }
        let _ = try self.emit_split_clause(label, clause, stage, self.effect_handlers, operation, 'null',
                                           environment=context, define_only=true)
        try self.emit_cursor_request(label, stage, names, operation, request, prefix, condition, alternate, resume_body, owner is Signature, element)
        let ty = self.layouts.llvm_type(kind)
        let args = `ptr {cursor.value}, i32 {total}, ptr {self.effect_handlers}, ptr {self.effect_signal}, ptr {context}`
        let result = self.output(`call {ty} @{label}.pull({args})`)
        try self.check_effect_abort()
        self.release_temporaries(start)
        self.effect_signal := previous
        return Ok(Operand { kind: kind, value: result, owned: true })

    fn emit_cursor_request(self, label: string, stage: EffectResumption, names: list[string], operation: Signature,
                           request: Node, prefix: list[Node], test_node: Option[Node], alternate: list[Node],
                           body: list[Node], loop_body: bool, element: string) -> Result[None, CodegenError]:
        let walker = self.suspension_emitter(None)
        let reducing = names.len() == 2
        let ty = self.layouts.llvm_type(stage.returned)
        let cursor = Operand { kind: `Iterator[{element}]`, value: '%cursor' }
        let position = walker.entry_slot(self.layouts.element_storage_type(element))
        let total = walker.entry_slot('i32')
        walker.lines.append(`    store i32 %initial, ptr {total}`)
        walker.lines.append('    br label %pull')
        walker.lines.append('pull:')
        walker.iterator_pull(cursor, position, 'item', 'empty', 'failed')
        walker.lines.append('empty:')
        let final_value = reducing ? walker.output(`load i32, ptr {total}`) : '0'
        let completed = walker.pack_result(stage.returned, final_value, success=true)
        walker.lines.append(`    ret {ty} {completed}`)
        walker.lines.append('failed:')
        let failed = walker.pack_result(stage.returned, walker.iterator_failure(cursor), success=false)
        walker.lines.append(`    ret {ty} {failed}`)
        walker.lines.append('item:')
        if reducing:
            walker.values.set(names.get(0), StorageSlot { kind: 'int32', address: total })
        let item = Operand { kind: element, value: walker.load_element(position, element), owned: self.needs_storage(element) }
        walker.bind(names.get(names.len() - 1), item)
        if try walker.block(prefix, scoped=true):
            return Err(unsupported(request))
        if test_node is Node:
            let matches = try walker.condition(test_node)
            walker.lines.append(`    br i1 {matches}, label %request, label %advance`)
            walker.lines.append('advance:')
            if reducing:
                if (alternate.len() != 1 or alternate.get(0).kind != 'ReturnStatement' or
                    alternate.get(0).children.len() != 1 or not self.tail_capture_quiet(alternate.get(0).children.get(0))):
                    return Err(unsupported(test_node))
                let expression = alternate.get(0).children.get(0)
                let changed = try walker.convert(try walker.expression(expression), 'int32', expression)
                walker.lines.append(`    store i32 {changed.value}, ptr {total}`)
            else if try walker.block(alternate, scoped=true):
                return Err(unsupported(test_node))
            walker.unwind(0)
            walker.lines.append('    br label %pull')
            walker.lines.append('request:')
        let kinds = [cursor.kind, 'int32', element]
        let shape = self.effect_storage_type(kinds)
        let frame = walker.entry_slot(shape)
        walker.save_suspension_value(frame, shape, 0, cursor)
        let carried = walker.output(`load i32, ptr {total}`)
        walker.save_suspension_value(frame, shape, 1, Operand { kind: 'int32', value: carried })
        walker.save_suspension_value(frame, shape, 2, item)
        let used = walker.entry_slot('i1')
        walker.lines.append(`    store i1 false, ptr {used}`)
        let active = EffectResumption { ...stage, frame: frame, original_used: used }
        let payload_type = walker.effect_argument_type(operation)
        let payload = walker.suspended_payload(operation, payload_type)
        try walker.save_operation_arguments(request, operation, payload_type, payload)
        let inputs = walker.split_clause_arguments(active, '%environment', payload, true)
        let answer = walker.output(`call {ty} @{label}.clause({', '.join(inputs)})`)
        walker.release_temporaries(0)
        walker.lines.append(`    ret {ty} {answer}`)
        let parameters = 'ptr %cursor, i32 %initial, ptr %handlers, ptr %signal, ptr %environment'
        let header = `internal {ty} @{label}.pull({parameters})`
        self.native_declarations.set(`@{label}.pull`, '\n'.join(walker.defined_function(header, walker.lines)))
        let resumed = self.suspension_emitter(None)
        resumed.returns := stage.returned
        resumed.effect_returns := true
        resumed.effect_handlers := '%handlers'
        resumed.effect_signal := '%signal'
        resumed.replaced_perform := request.token
        resumed.performed_value := stage.argument
        let address = resumed.output(`getelementptr inbounds {shape}, ptr %frame, i32 0, i32 0`)
        let shared = resumed.output(`load ptr, ptr {address}`)
        for index in 0..names.len():
            let offset = 3 - names.len() + index
            let field = resumed.output(`getelementptr inbounds {shape}, ptr %frame, i32 0, i32 {offset}`)
            let saved_kind = kinds.get(offset)
            let saved = resumed.output(`load {self.layouts.payload_type(saved_kind)}, ptr {field}`)
            resumed.bind(names.get(index), Operand { kind: saved_kind, value: saved })
        let next = '0'
        if loop_body:
            let labels = LoopLabels { entry: 'advance', exit: 'stop', scope_start: resumed.managed_slots.len(),
                                      task_scope_depth: resumed.task_scopes.len() }
            resumed.loops.append(labels)
            let exits = try resumed.block(body, scoped=true)
            let _ = resumed.loops.pop()
            let slot = resumed.values.get(names.get(0))
            if slot is not StorageSlot:
                return Err(unsupported(request))
            if not exits:
                resumed.lines.append('    br label %advance')
            resumed.lines.append('stop:')
            let stopped = resumed.load_slot(slot, slot.kind)
            let finished = resumed.pack_result(stage.returned, stopped.value, success=true)
            try resumed.emit_return_value(Operand { kind: stage.returned, value: finished, owned: true })
            resumed.lines.append('advance:')
            next := resumed.load_slot(slot, slot.kind).value
        else if reducing:
            let steps: list[Node] = []
            for index in 0..(body.len() - 1):
                steps.append(body.get(index))
            let last = body.get(body.len() - 1)
            if last.kind != 'ReturnStatement' or last.children.len() != 1 or (try resumed.block(steps, scoped=false)):
                return Err(unsupported(last))
            let value = last.children.get(0)
            let updated = try resumed.convert(try resumed.expression(value), 'int32', value)
            next := updated.value
        else if try resumed.block(body, scoped=true):
            return Err(unsupported(request))
        let args = `ptr {shared}, i32 {next}, ptr %handlers, ptr %signal, ptr %environment`
        let result = resumed.output(`call {ty} @{label}.pull({args})`)
        try resumed.check_effect_abort()
        try resumed.emit_return_value(Operand { kind: stage.returned, value: result, owned: true })
        let callback = `internal {ty} {stage.callback}(i32 %answer, ptr %handlers, ptr %signal, ptr %frame, ptr %environment)`
        self.native_declarations.set(stage.callback, '\n'.join(resumed.defined_function(callback, resumed.lines)))
        return Ok(None)

    # A fresh one-item range has no mutable aliases and cannot invalidate
    # its cursor. Finish the callback's blocking prefix before asking for
    # the answer. Each resumed accumulator then becomes an ordinary Ok.
    fn singleton_reduce(self, call: Node, operation: string, pending: list[Node], placeholders: list[string]) -> Option[Node]:
        let result_kind = self.node_kind(call)
        if (call.children.len() != 3 or self.signatures.get(qualified(self.scope, call.value)) is Signature or
            sum_parts(result_kind) != ['int32', PIPELINE_ERROR_KIND]):
            return None
        let source = call.children.get(0)
        let seed = call.children.get(1)
        let supplied = call.children.get(2)
        if (source.kind != 'CallExpression' or source.value != 'range' or not self.inline_range(source) or source.children.len() != 2 or
            seed.kind != 'IntegerLiteral' or supplied.kind != 'Identifier' or self.local_or_global(supplied.value) is StorageSlot):
            return None
        let lower = source.children.get(0)
        let upper = source.children.get(1)
        if (lower.kind != 'IntegerLiteral' or upper.kind != 'IntegerLiteral' or
            lower.value != '0' and not self.positive_loop_count(lower.value) or not self.positive_loop_count(upper.value) or
            int64(upper.value) - int64(lower.value) != 1):
            return None
        let callback = self.signatures.get(qualified(self.scope, supplied.value))
        let info = self.kinds.get(key(supplied.kind, supplied.token, supplied.value))
        if (info is not Annotation or info.reference_module != self.scope or info.reference_name != supplied.value or
            callback is not Signature or callback.parameter_types != ['int32', 'int32'] or callback.return_type != 'int32' or
            callback.asynchronous or callback.measure_group != '' or callback.generics.names.len() != 0 or callback.body.len() == 0):
            return None
        let last = callback.body.len() - 1
        let returned = callback.body.get(last)
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
            return None
        let expression = returned.children.get(0)
        if (expression.kind != 'BinaryExpression' or expression.children.get(0).kind != 'Identifier' or
            expression.children.get(0).value != callback.parameters.get(0).value):
            return None
        let request = expression.children.get(1)
        if (request.kind != 'PerformExpression' or request.children.len() != 2 or self.effect_key(request.children.get(1)) != operation or
            request.children.get(0).kind != 'Identifier' or request.children.get(0).value != callback.parameters.get(1).value or
            self.node_kind(request) != 'int32'):
            return None
        let names = [callback.parameters.get(0).value, callback.parameters.get(1).value]
        let values = [seed, lower]
        for index in 0..last:
            let command = callback.body.get(index)
            if command.kind == 'VariableDeclaration' and command.children.len() > 0 and command.value not in names:
                let input = command.children.get(command.children.len() - 1)
                if (input.kind != 'CallExpression' or input.value != 'input' or self.node_kind(command) != 'string' or
                    not self.suspension_prefix_expression(input)):
                    return None
                names.append(command.value)
                values.append(self.stage_binding(input, 'string', pending, placeholders))
                continue
            if command.kind != 'CallExpression' or command.value != 'print' or command.children.len() != 1:
                return None
            let text = command.children.get(0)
            if text.kind != 'Identifier' or text.value not in names or not self.echo_identifier(command, text.value):
                return None
            for part in 0..names.len():
                if names.get(part) == text.value:
                    pending.append(Node(command.kind, command.value, command.token, [values.get(part)]))
        let applied = Node(request.kind, request.value, request.token, [lower, request.children.get(1)])
        let answer = self.stage_binding(applied, 'int32', pending, placeholders)
        let total = Node(expression.kind, expression.value, expression.token, [seed, answer])
        let result = Node('CallExpression', 'Ok', call.token, [total])
        let id = key(result.kind, result.token, result.value)
        placeholders.append(id)
        self.kinds.set(id, Annotation { kind: result.kind, token: result.token, value: result.value, inferred: result_kind })
        return result

    # A handler that resumes once per iterator item shares its cursor
    # with every copy. Forward the callback's second operation into the
    # existing cursor frame. Only a discarded Ok(answer) may disappear.
    fn forwarded_iterator_body(self, entry: Signature, subject: Node) -> list[Node]:
        let returned = entry.body.get(0)
        if (returned.kind != 'ReturnStatement' or returned.children.len() != 1 or subject.children.len() != 2 or
            entry.measure_group != '' or entry.asynchronous or entry.generics.names.len() != 0 or self.has_precondition(entry)):
            return []
        let inner = returned.children.get(0)
        if inner.kind != 'HandleExpression' or inner.children.len() != 2:
            return []
        let call = inner.children.get(0)
        let clause = inner.children.get(1)
        if (call.kind != 'CallExpression' or call.children.len() != 0 or call.value != entry.parameters.get(0).value or
            clause.children.len() != 4 or clause.children.get(3).children.len() != 0):
            return []
        let iteration = clause.children.get(0)
        let finish = clause.children.get(1)
        if (iteration.kind != 'ForStatement' or iteration.children.len() != 3 or
            iteration.children.get(0).children.len() != 1 or iteration.children.get(2).children.len() != 1 or
            finish.kind != 'ReturnStatement' or finish.children.len() != 1):
            return []
        let source = iteration.children.get(1)
        let binding = iteration.children.get(0).children.get(0)
        let action = iteration.children.get(2).children.get(0)
        let result = finish.children.get(0)
        if (source.kind != 'Identifier' or source.value != entry.parameters.get(1).value or
            iterator_element(self.node_kind(source)) != 'int32' or binding.kind != 'IdentifierPattern' or
            action.kind != 'ResumeExpression' or action.children.len() != 1 or action.children.get(0).kind != 'Identifier' or
            action.children.get(0).value != binding.value or result.kind != 'CallExpression' or result.value != 'Ok' or
            result.children.len() != 1 or result.children.get(0).kind != 'IntegerLiteral'):
            return []
        let supplied = subject.children.get(0)
        if supplied.kind != 'Identifier' or self.local_or_global(supplied.value) is StorageSlot or subject.children.get(1).kind == 'NamedArgument':
            return []
        let callback = self.signatures.get(qualified(self.scope, supplied.value))
        if (callback is not Signature or callback.module_name != self.scope or callback.asynchronous or
            callback.parameters.len() != 0 or callback.body.len() != 3 or callback.generics.names.len() != 0 or
            callback.measure_group != '' or callback.return_type != entry.return_type or self.has_precondition(callback)):
            return []
        let first = callback.body.get(0)
        let second = callback.body.get(1)
        let complete = callback.body.get(2)
        if (first.kind != 'VariableDeclaration' or first.children.len() == 0 or self.node_kind(first) != 'int32' or
            second.kind != 'VariableDeclaration' or second.children.len() == 0 or self.node_kind(second) != 'int32' or
            complete.kind != 'ReturnStatement' or complete.children.len() != 1):
            return []
        let initial = first.children.get(first.children.len() - 1)
        let request = second.children.get(second.children.len() - 1)
        let answer = complete.children.get(0)
        if (initial.kind != 'PerformExpression' or initial.children.len() != 1 or
            self.effect_key(initial.children.get(0)) != self.effect_key(clause.children.get(2)) or
            request.kind != 'PerformExpression' or request.children.len() != 2 or request.children.get(0).kind != 'Identifier' or
            request.children.get(0).value != first.value or self.effect_key(request.children.get(1)) == self.effect_key(clause.children.get(2)) or
            answer.kind != 'CallExpression' or answer.value != 'Ok' or answer.children.len() != 1 or
            answer.children.get(0).kind != 'Identifier' or answer.children.get(0).value != second.value):
            return []
        let forwarded = Node(request.kind, request.value, request.token, [action.children.get(0), request.children.get(1)])
        return [subject.children.get(1), result.children.get(0), binding, forwarded]

    # For a bounded literal source with the same operation on success
    # and failure, perform the fallible part once before dispatch. The
    # resulting prefix, operation argument and post-iteration suffix all
    # belong to that snapshot, so catch/continue never retries the call.
    fn expand_caught_iterations(self, commands: list[Node], routine: Signature, operation: string,
                                placeholders: list[string]) -> list[Node]:
        if commands.len() != 3 or sum_parts(routine.return_type) != ['string', 'string']:
            return commands
        let initial = commands.get(0)
        let iteration = commands.get(1)
        let returned = commands.get(2)
        if (initial.kind != 'VariableDeclaration' or self.node_kind(initial) != 'string' or initial.children.len() == 0 or
            iteration.kind != 'ForStatement' or iteration.children.len() != 3 or returned.kind != 'ReturnStatement'):
            return commands
        let empty = initial.children.get(initial.children.len() - 1)
        let names = iteration.children.get(0).children
        let source = iteration.children.get(1)
        let body = iteration.children.get(2).children
        if (empty.kind != 'StringLiteral' or empty.value != '' or names.len() != 1 or names.get(0).kind != 'IdentifierPattern' or
            source.kind != 'ListLiteral' or source.children.len() == 0 or source.children.len() > 8 or body.len() != 2):
            return commands
        let attempt = body.get(0)
        let after = body.get(1)
        if (attempt.kind != 'TryStatement' or attempt.children.len() != 2 or attempt.children.get(1).kind != 'CatchClause' or
            attempt.children.get(1).children.len() != 2 or attempt.children.get(1).children.get(0).kind != 'IdentifierPattern'):
            return commands
        let protected = attempt.children.get(0)
        let catcher = attempt.children.get(1)
        let recovery = catcher.children.get(1)
        if (protected.children.len() != 1 or recovery.children.len() != 2 or recovery.children.get(1).kind != 'ContinueStatement' or
            catcher.children.get(0).value == initial.value or names.get(0).value == initial.value):
            return commands
        let success = protected.children.get(0)
        let failure = recovery.children.get(0)
        for step in [success, failure, after]:
            if (step.kind != 'AssignmentExpression' or step.token.value != ':=' or step.children.get(0).kind != 'Identifier' or
                step.children.get(0).value != initial.value):
                return commands
            let text = step.children.get(1)
            if (text.kind != 'StringTemplate' or text.children.len() != (step is after ? 2 : 3) or
                text.children.get(0).kind != 'Identifier' or text.children.get(0).value != initial.value):
                return commands
        let valid = success.children.get(1)
        let invalid = failure.children.get(1)
        let suffix = after.children.get(1)
        let checked = valid.children.get(1)
        let reason = invalid.children.get(1)
        if (suffix.children.get(1).kind != 'TemplateText' or reason.kind != 'Identifier' or reason.value != catcher.children.get(0).value or
            checked.kind != 'TryExpression' or checked.children.len() != 1 or not self.suspension_input_call(checked.children.get(0))):
            return commands
        let yes = valid.children.get(2)
        let no = invalid.children.get(2)
        for request in [yes, no]:
            if (request.kind != 'PerformExpression' or request.children.len() != 2 or self.node_kind(request) != 'string' or
                request.children.get(0).kind != 'StringLiteral' or self.effect_key(request.children.get(1)) != operation):
                return commands
        let steps = [initial]
        for item in source.children:
            if item.kind != 'StringLiteral' and (item.kind != 'Identifier' or routine.parameter_index(item.value) < 0):
                return commands
            let key = self.stage_binding(yes.children.get(0), 'string', steps, placeholders)
            let ending = Node(suffix.kind, suffix.value, suffix.token, [suffix.children.get(1)])
            let trail = self.stage_binding(ending, 'string', steps, placeholders)
            let value = self.replace_lambda_parameter(checked, names.get(0).value, item)
            let left = Node(valid.kind, valid.value, valid.token, [valid.children.get(0), value])
            let right = Node(invalid.kind, invalid.value, invalid.token, [invalid.children.get(0), reason])
            let write = Node(success.kind, success.value, success.token, [success.children.get(0), left])
            let recover = Node(failure.kind, failure.value, failure.token, [failure.children.get(0), right])
            let change = Node(failure.kind, failure.value, failure.token, [key, no.children.get(0)])
            let skip = Node(failure.kind, failure.value, failure.token, [trail, empty])
            let block = Node(protected.kind, protected.value, protected.token, [write])
            let fallback = Node(recovery.kind, recovery.value, recovery.token, [recover, change, skip])
            let caught = Node(catcher.kind, catcher.value, catcher.token, [catcher.children.get(0), fallback])
            steps.append(Node(attempt.kind, '@effect.prepare', attempt.token, [block, caught]))
            let request = Node(yes.kind, yes.value, yes.token, [key, yes.children.get(1)])
            let answer = self.stage_binding(request, 'string', steps, placeholders)
            let text = Node(valid.kind, valid.value, valid.token, [valid.children.get(0), answer, trail])
            steps.append(Node(after.kind, after.value, after.token, [after.children.get(0), text]))
        steps.append(returned)
        return steps

    # A straight-line producer with literal inputs may alternate updates
    # and delegated calls. Preserve those mutations in source order;
    # snapshots copy the scalar slots but keep the same list identity.
    fn linear_handler_calls(self, commands: list[Node], prefix: list[Node], binding: Node, handler: Node,
                            names: set[string], placeholders: list[string]) -> list[Node]:
        let call = handler.children.get(0)
        if (call.kind != 'CallExpression' or call.children.len() != 0 or names.contains(call.value) or
            names.contains(binding.value) or binding.value == '_'):
            return commands
        let source = self.signatures.get(qualified(self.scope, call.value))
        if (source is not Signature or source.module_name != self.scope or source.parameters.len() != 0 or source.body.len() < 2 or
            source.body.len() > 16 or source.asynchronous or source.generics.names.len() != 0 or
            source.measure_group != '' or self.has_precondition(source) or source.return_type != self.node_kind(binding)):
            return commands
        let finish = source.body.get(source.body.len() - 1)
        if finish.kind != 'ReturnStatement' or finish.children.len() != 1 or not self.tail_capture_quiet(finish.children.get(0)):
            return commands
        let clauses: map[string, Node] = {}
        for index in 1..handler.children.len():
            let clause = handler.children.get(index)
            if clause.children.len() < 3 or clause.children.get(clause.children.len() - 1).children.len() != 1:
                return commands
            clauses.set(self.effect_key(clause.children.get(clause.children.len() - 2)), clause)
        let steps: list[Node] = [...prefix]
        let used: set[string] = {}
        let resumed = false
        for index in 0..(source.body.len() - 1):
            let statement = source.body.get(index)
            let request = statement
            if statement.kind == 'VariableDeclaration' and statement.children.len() > 0:
                if (statement.value == '_' or statement.value == binding.value or names.contains(statement.value) or
                    used.contains(statement.value) or self.references_loop_index(commands, statement.value)):
                    return commands
                used.add(statement.value)
                request := statement.children.get(statement.children.len() - 1)
            if request.kind != 'PerformExpression' or request.children.len() != 2 or not self.stage_literal(request.children.get(0), {}):
                return commands
            let clause = clauses.get(self.effect_key(request.children.get(1)))
            if clause is not Node:
                return commands
            let count = clause.children.len() - 2
            let name = clause.children.get(count + 1).children.get(0).value
            if names.contains(name):
                return commands
            let answer: Option[Node] = None
            for part in 0..count:
                let action = self.replace_lambda_parameter(clause.children.get(part), name, request.children.get(0))
                if action.kind == 'ForStatement':
                    if part + 2 != count or action.children.get(0).children.len() != 1 or name == action.children.get(0).children.get(0).value:
                        return commands
                    answer := self.literal_forwarding_loop(action, steps, names, placeholders)
                    resumed := true
                    break
                if part == count - 1:
                    answer := self.delegated_answer([action])
                else if self.suspension_quiet_statement(action, names, false) or self.staged_append(action, names):
                    steps.append(action)
                else:
                    return commands
            if answer is not Node:
                return commands
            if statement is request:
                if answer.kind != 'NoneLiteral':
                    return commands
            else:
                if not self.tail_capture_quiet(answer) or self.node_kind(answer) != self.node_kind(statement):
                    return commands
                let fields: list[Node] = [...statement.children]
                fields.set(fields.len() - 1, answer)
                steps.append(Node(statement.kind, statement.value, statement.token, fields))
        if not resumed or not self.stage_literal(finish.children.get(0), used):
            return commands
        let fields: list[Node] = [...binding.children]
        fields.set(fields.len() - 1, finish.children.get(0))
        steps.append(Node(binding.kind, binding.value, binding.token, fields))
        for position in (prefix.len() + 1)..commands.len():
            steps.append(commands.get(position))
        return steps

    # A literal equality guard identifies the unique iteration that
    # resumes. Earlier requests still run, including their side effects.
    fn literal_forwarding_loop(self, iteration: Node, steps: list[Node], names: set[string],
                               placeholders: list[string]) -> Option[Node]:
        let variables = iteration.children.get(0).children
        let domain = iteration.children.get(1)
        let body = iteration.children.get(2).children
        if (variables.len() != 1 or variables.get(0).kind != 'IdentifierPattern' or domain.kind != 'RangeExpression' or
            domain.value != '..' or domain.children.len() != 2 or body.len() < 2):
            return None
        let lower = domain.children.get(0)
        let upper = domain.children.get(1)
        let index_name = variables.get(0).value
        if (lower.kind != 'IntegerLiteral' or lower.value != '0' or upper.kind != 'IntegerLiteral' or
            not self.positive_loop_count(upper.value) or int64(upper.value) > 8 or names.contains(index_name)):
            return None
        let capture = body.get(0)
        let condition = body.get(1)
        if (capture.kind != 'VariableDeclaration' or capture.children.len() == 0 or names.contains(capture.value) or
            capture.value == index_name or condition.kind != 'ConditionalStatement' or condition.children.len() != 1):
            return None
        let value = capture.children.get(capture.children.len() - 1)
        let branch = condition.children.get(0)
        let test = branch.children.get(0)
        let selected = branch.children.get(1).children
        if (value.kind != 'PerformExpression' or value.children.len() != 2 or not self.suspension_type(self.node_kind(value)) or
            not self.literal_index_test(test, index_name) or selected.len() == 0):
            return None
        let limit = test.children.get(1)
        if (limit.value != '0' and not self.positive_loop_count(limit.value) or int64(limit.value) >= int64(upper.value)):
            return None
        for index in 0..(int64(limit.value) + 1):
            let ordinal = Node(lower.kind, `{index}`, lower.token, [])
            let site = key(ordinal.kind, ordinal.token, ordinal.value)
            if self.kinds.get(site) is None:
                self.kinds.set(site, Annotation { kind: ordinal.kind, token: ordinal.token, value: ordinal.value, inferred: self.node_kind(lower) })
                placeholders.append(site)
            let operation = self.replace_lambda_parameter(value, index_name, ordinal)
            if not self.tail_capture_quiet(operation.children.get(0)):
                return None
            let held = self.stage_binding(operation, self.node_kind(operation), steps, placeholders)
            let complete = index == int64(limit.value)
            let actions = complete ? selected : body
            let start: int64 = complete ? 0 : 2
            for part in start..actions.len():
                let action = self.replace_lambda_parameter(actions.get(part), capture.value, held)
                action := self.replace_lambda_parameter(action, index_name, ordinal)
                if complete and part + 1 == actions.len():
                    return self.delegated_answer([action])
                if not self.suspension_quiet_statement(action, names, false):
                    return None
                steps.append(action)
        return None

    # A bounded fold can delegate after (rather than before) each
    # resume. Replay those suffixes in reverse call order, passing each
    # result to the next request. Only an unobservable, non-overflowing
    # private cleanup counter can be omitted on a discarded snapshot.
    fn delayed_range_requests(self, commands: list[Node], prefix: list[Node], subject: Node, routine: Signature,
                              call: Node, clause: Node, binding: Node, placeholders: list[string]) -> list[Node]:
        let argument = call.children.get(0)
        if (prefix.len() != 1 or routine.parameters.len() != 1 or subject.children.len() != 1 or
            argument.kind != 'Identifier' or routine.parameter_index(argument.value) != 0 or
            self.node_kind(binding) != 'int32' or commands.len() <= 2):
            return []
        let bound = subject.children.get(0)
        if bound.kind != 'IntegerLiteral' or not self.positive_loop_count(bound.value) or int64(bound.value) > 8:
            return []
        let target = self.signatures.get(qualified(self.scope, call.value))
        if (target is not Signature or target.body.len() != 3 or target.parameters.len() != 1 or target.module_name != self.scope or
            target.generics.names.len() != 0 or target.asynchronous or target.measure_group != '' or target.return_type != 'int32' or
            target.parameter_types != routine.parameter_types or self.has_precondition(target)):
            return []
        let counter = prefix.get(0)
        let initial = target.body.get(0)
        let iteration = target.body.get(1)
        let finish = target.body.get(2)
        if (counter.kind != 'VariableDeclaration' or counter.children.len() == 0 or self.node_kind(counter) != 'int32' or
            counter.children.get(counter.children.len() - 1).kind != 'IntegerLiteral' or counter.children.get(counter.children.len() - 1).value != '0' or
            initial.kind != 'VariableDeclaration' or initial.children.len() == 0 or self.node_kind(initial) != 'int32' or
            initial.children.get(initial.children.len() - 1).kind != 'IntegerLiteral' or self.references_loop_index(commands, initial.value) or
            iteration.kind != 'ForStatement' or iteration.children.len() != 3 or finish.kind != 'ReturnStatement' or finish.children.len() != 1 or
            finish.children.get(0).kind != 'Identifier' or finish.children.get(0).value != initial.value):
            return []
        let domain = iteration.children.get(1)
        let body = iteration.children.get(2)
        if (domain.kind != 'RangeExpression' or domain.value != '..' or domain.children.len() != 2 or
            domain.children.get(0).kind != 'IntegerLiteral' or domain.children.get(0).value != '0' or
            domain.children.get(1).kind != 'Identifier' or target.parameter_index(domain.children.get(1).value) != 0 or
            body.children.len() != 1):
            return []
        let update = body.children.get(0)
        if (update.kind != 'AssignmentExpression' or update.children.get(0).kind != 'Identifier' or
            update.children.get(0).value != initial.value or update.token.value != ':='):
            return []
        let add = update.children.get(1)
        if (add.kind != 'BinaryExpression' or add.value != '+' or add.children.get(0).kind != 'Identifier' or
            add.children.get(0).value != initial.value):
            return []
        let pick = add.children.get(1)
        if (pick.kind != 'PerformExpression' or pick.children.len() != 1 or
            self.effect_key(pick.children.get(0)) != self.effect_key(clause.children.get(1))):
            return []
        let protected = clause.children.get(0)
        if (protected.children.len() != 2 or protected.children.get(0).children.len() != 3 or
            protected.children.get(1).kind != 'FinallyClause' or protected.children.get(1).children.len() != 1):
            return []
        let increment = protected.children.get(1).children.get(0)
        if (increment.kind != 'AssignmentExpression' or increment.token.value != ':=' or
            increment.children.get(0).kind != 'Identifier' or increment.children.get(0).value != counter.value):
            return []
        let plus = increment.children.get(1)
        if (plus.kind != 'BinaryExpression' or plus.value != '+' or plus.children.get(0).kind != 'Identifier' or
            plus.children.get(0).value != counter.value or plus.children.get(1).kind != 'IntegerLiteral' or plus.children.get(1).value != '1'):
            return []
        let actions = protected.children.get(0).children
        let first = actions.get(0)
        let next = actions.get(1)
        let returned = actions.get(2)
        for local_binding in [first, next]:
            if (local_binding.kind != 'VariableDeclaration' or local_binding.children.len() == 0 or
                self.node_kind(local_binding) != 'int32' or local_binding.value == counter.value or local_binding.value == initial.value):
                return []
        let copy = first.children.get(first.children.len() - 1)
        let request = next.children.get(next.children.len() - 1)
        if (copy.kind != 'ResumeExpression' or copy.children.len() != 1 or copy.children.get(0).kind != 'IntegerLiteral' or
            request.kind != 'PerformExpression' or request.children.len() != 2 or request.children.get(0).kind != 'Identifier' or
            request.children.get(0).value != first.value or returned.kind != 'ReturnStatement' or returned.children.len() != 1 or
            not self.tail_capture_quiet(returned.children.get(0)) or self.references_loop_index([returned], first.value)):
            return []
        let values: map[string, Node] = {}
        values.set(self.effect_key(pick.children.get(0)), copy.children.get(0))
        let replaced = self.replace_literal_answer(iteration, values)
        if self.count_effect_requests([replaced], self.effect_key(pick.children.get(0))) != 0:
            return []
        let loop_node = self.replace_lambda_parameter(replaced, domain.children.get(1).value, bound)
        let steps = [counter, initial, loop_node]
        let input = finish.children.get(0)
        for index in 0..int64(bound.value):
            let forwarded = Node(request.kind, request.value, request.token, [input, request.children.get(1)])
            let result = self.stage_binding(forwarded, 'int32', steps, placeholders)
            let value = self.replace_lambda_parameter(returned.children.get(0), next.value, result)
            input := self.stage_binding(value, 'int32', steps, placeholders)
            steps.append(increment)
        let fields: list[Node] = [...binding.children]
        fields.set(fields.len() - 1, input)
        steps.append(Node(binding.kind, binding.value, binding.token, fields))
        for position in 2..commands.len():
            steps.append(commands.get(position))
        return steps
