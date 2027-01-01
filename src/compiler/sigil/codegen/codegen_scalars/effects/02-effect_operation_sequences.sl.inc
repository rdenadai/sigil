    fn emit_binding_stages(self, label: string, first: EffectResumption, discard: string,
                           suspension: EffectSuspension, provider: Option[ScalarFunction]) -> Result[None, CodegenError]:
        let saved: list[Node] = [...suspension.bindings]
        let last = suspension.stages.len() - 1
        let current = first
        let operation = suspension.operation
        for index in 0..last:
            let stage = suspension.stages.get(index)
            let next = suspension.stages.get(index + 1)
            let entry = index == 0 ? first.callback : `{first.callback}.{index}`
            let callback = `{first.callback}.{index + 1}`
            let action = label
            if suspension.stage_clauses.len() != 0:
                let clause = suspension.stage_clauses.get(index + 1)
                action := `{label}.stage.{index + 1}`
                operation := try self.effect_operation(clause.children.get(clause.children.len() - 2))
                let resumed = EffectResumption { ...first, argument: operation.return_type, callback: callback }
                let _ = try self.emit_split_clause(action, clause, resumed, '', operation, '', environment='%environment',
                                                   define_only=true, shared=suspension.stage_captures)
            try self.emit_binding_stage(action, entry, callback, current, suspension, stage, next, saved, provider, operation, discard)
            current := EffectResumption { ...current, argument: operation.return_type }
            for stored_binding in stage.statement.children.get(0).children:
                if stored_binding.kind in ['VariableDeclaration', 'ConstantDeclaration', 'SuspensionInput']:
                    saved.append(stored_binding)
            for input in next.statement.children.get(1).children:
                saved.append(input)
        let final = EffectResumption { ...current, callback: `{first.callback}.{last}` }
        let tail = EffectSuspension(suspension.computation, operation, suspension.stages.get(last).request,
                                   suspension.cleanup, [], saved, suspension.outer_prefix_count,
                                   suspension.remainder, suspension.frame_kinds, None)
        return self.emit_suspended_effect(final, discard, tail, provider=provider, staged=true)

    fn emit_binding_stage(self, label: string, entry: string, callback: string, first: EffectResumption,
                          suspension: EffectSuspension, current: EffectAppendStage, next: EffectAppendStage,
                          saved: list[Node], provider: Option[ScalarFunction], operation: Signature,
                          discard: string) -> Result[None, CodegenError]:
        let continuation = self.suspension_emitter(provider)
        continuation.returns := first.returned
        continuation.effect_returns := true
        continuation.effect_handlers := '%handlers'
        continuation.effect_signal := '%signal'
        continuation.replaced_perform := current.request.token
        continuation.performed_value := first.argument
        let kinds = suspension.frame_kinds
        let shape = self.effect_storage_type(kinds)
        let parameters = suspension.computation.parameters
        continuation.bind_suspension_values('%frame', shape, kinds, parameters)
        continuation.bind_suspension_values('%frame', shape, kinds, saved, offset=parameters.len())
        let body = current.statement.children.get(0).children
        let binding = body.get(0)
        if binding.kind != 'SuspensionInput' and (try continuation.block_with_frame_inputs(body, saved, kinds, parameters.len())):
            return Err(unsupported(binding))
        let frame = continuation.entry_slot(shape)
        let previous = continuation.output(`load {shape}, ptr %frame`)
        continuation.lines.append(`    store {shape} {previous}, ptr {frame}`)
        # The copied frame contains the values at entry. Publish updated
        # locals to the child frame only; sibling resumptions still start
        # from the parent version. This callback owns the new values until
        # its child returns, just as for declarations introduced below.
        let existing = [...parameters, ...saved]
        for index in 0..existing.len():
            let name = existing.get(index).value
            if not self.effect_factory_binding_written(body, name):
                continue
            let slot = continuation.values.get(name)
            if slot is not StorageSlot or slot.kind != kinds.get(index):
                return Err(unsupported(existing.get(index)))
            continuation.save_suspension_value(frame, shape, index, continuation.load_slot(slot, slot.kind))
        let position = parameters.len() + saved.len() - 1
        # The current callback owns these locals until the next clause and
        # all of its resumptions return. Each child retains its own bindings.
        for stored_binding in body:
            if stored_binding.kind not in ['VariableDeclaration', 'ConstantDeclaration', 'SuspensionInput']:
                continue
            position += 1
            let answer = Operand { kind: first.argument, value: '%answer' }
            if stored_binding.kind != 'SuspensionInput':
                let slot = continuation.values.get(stored_binding.value)
                if slot is not StorageSlot:
                    return Err(unsupported(stored_binding))
                answer := continuation.load_slot(slot, slot.kind)
            continuation.save_suspension_value(frame, shape, position, answer)
        for input in next.statement.children.get(1).children:
            position += 1
            let source = input.children.get(0)
            let operand = try continuation.convert(try continuation.expression(source), kinds.get(position), source)
            continuation.save_suspension_value(frame, shape, position, continuation.hold_argument(operand))
        let consumed = continuation.entry_slot('i1')
        continuation.lines.append(`    store i1 false, ptr {consumed}`)
        let resumption = EffectResumption { ...first, callback: callback, handlers: '%handlers', signal: '%signal',
                                            frame: frame, original_used: consumed }
        let payload_shape = self.effect_argument_type(operation)
        let payload = continuation.suspended_payload(operation, payload_shape)
        try continuation.save_operation_arguments(next.request, operation, payload_shape, payload)
        let arguments = continuation.split_clause_arguments(resumption, '%environment', payload, true)
        let returned = self.layouts.llvm_type(first.returned)
        let next_binding = next.statement.children.get(0).children.get(0)
        let source = next_binding.children.get(next_binding.children.len() - 1)
        let match_gate = next_binding.kind == 'MatchStatement' or self.materialized_guard(next_binding)
        let guard = source.kind == 'CoalesceExpression' or match_gate
        let stored_type = self.layouts.payload_type(first.returned)
        let selected = guard ? continuation.entry_slot(stored_type) : ''
        let id = continuation.next_label()
        if guard:
            let index = match_gate ? position : suspension.computation.parameter_index(source.children.get(0).value)
            continuation.emit_option_guard(suspension, index, resumption, selected, id, match_gate, environment='%environment')
        let result = continuation.invoke_split(returned, `@{label}.clause`, ', '.join(arguments))
        if suspension.cleanup.len() != 0:
            # A non-consuming resume leaves this stage's original pending,
            # even when all resumed copies reached the final return.
            continuation.emit_split_discard(continuation.next_label(), consumed, discard, frame)
        if guard:
            continuation.lines.append(`    store {stored_type} {result}, ptr {selected}`)
            continuation.lines.append(`    br label %effect_coalesced{id}`)
            continuation.lines.append(`effect_coalesced{id}:`)
            result := continuation.output(`load {stored_type}, ptr {selected}`)
        try continuation.check_effect_abort()
        try continuation.emit_return_value(Operand { kind: first.returned, value: result, owned: self.needs_storage(first.returned) })
        let argument = self.layouts.payload_type(first.argument)
        let header = `internal {returned} {entry}({argument} %answer, ptr %handlers, ptr %signal, ptr %frame, ptr %environment)`
        self.native_declarations.set(entry, '\n'.join(continuation.defined_function(header, continuation.lines)))
        return Ok(None)

    fn stage_dispatches(self, suspension: EffectSuspension, clause: Node) -> bool:
        for action in suspension.stage_clauses:
            if action is clause:
                return true
        return false

    # A sequence of different multi-shot operations has one frame layout
    # and one environment but a separate answer type and payload per site.
    # Select by canonical operation identity, independently of clause order.
    fn operation_sequence(self, node: Node, kind: string) -> Option[EffectSuspension]:
        let subject = node.children.get(0)
        if subject.kind != 'CallExpression' or self.local_or_global(subject.value) is StorageSlot:
            return None
        let routine = self.suspension_routine(subject, kind)
        if (routine is not Signature or routine.parameters.len() != subject.children.len() or
            routine.measure_group != '' or routine.asynchronous or self.has_precondition(routine)):
            return None
        let handlers: map[string, Node] = {}
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if single_shot_clause(clause) is None:
                let reference = clause.children.get(clause.children.len() - 2)
                handlers.set(self.effect_key(reference), clause)
        if handlers.len() < 2:
            return None
        if handlers.len() == 2:
            let mixed = self.mixed_unit_sequence(routine, handlers)
            if mixed is EffectSuspension:
                return mixed
            let guarded = self.list_arm_sequence(routine, handlers)
            if guarded is EffectSuspension:
                return guarded
            let choice = self.optional_request_pair(routine, subject, handlers)
            if choice is EffectSuspension:
                return choice
        let statements = self.expose_sequence_wrapper(routine)
        let wrapped: Option[Node] = None
        let cleanup: list[Node] = []
        let prefix: list[Node] = []
        let outside: int64 = 0
        # A partial handler can leave several operations, each with a
        # distinct payload. Preserve the outer bindings for a discarded
        # frame and execute the post-handle suffix only on completion.
        let temp: list[string] = []
        let scoped = self.delegated_scope(statements, routine, subject, temp)
        if temp.len() > 0:
            for id in temp:
                let _ = self.kinds.remove(id)
            return None
        let envelope = scoped.get(scoped.len() - 1)
        if envelope.kind == 'EffectBoundTry' and envelope.children.len() == 3:
            wrapped := envelope
            cleanup := envelope.children.get(1).children
            outside := scoped.len() - 1
            for index in 0..outside:
                prefix.append(scoped.get(index))
            statements := envelope.children.get(0).children
            if statements.len() == 0:
                return None
            let initial = statements.get(0)
            if (initial.kind != 'VariableDeclaration' or initial.children.len() == 0 or
                not self.suspension_input_call(initial.children.get(initial.children.len() - 1))):
                return None
            prefix.append(initial)
            let remaining: list[Node] = []
            for index in 1..statements.len():
                remaining.append(statements.get(index))
            statements := remaining
        else if statements.len() == 1 and statements.get(0).kind == 'TryStatement':
            let block = statements.get(0)
            if block.children.len() != 2 or block.children.get(1).kind != 'FinallyClause':
                return None
            wrapped := block
            cleanup := block.children.get(1).children
            statements := block.children.get(0).children
        let stages: list[EffectAppendStage] = []
        let actions: list[Node] = []
        let seen: set[string] = {}
        let names: set[string] = {}
        let captures: set[string] = {}
        let kinds = routine.parameter_types.clone()
        for parameter in routine.parameters:
            names.add(parameter.value)
        for binding in prefix:
            let stored = self.node_kind(binding)
            if names.contains(binding.value) or not self.suspension_type(stored):
                return None
            names.add(binding.value)
            kinds.append(stored)
        for statement in statements:
            if statement.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or statement.children.len() == 0:
                break
            let request = statement.children.get(statement.children.len() - 1)
            if request.kind != 'PerformExpression':
                break
            let reference = request.children.get(request.children.len() - 1)
            let operation = self.effect_key(reference)
            let clause = handlers.get(operation)
            let stored = self.node_kind(statement)
            if (clause is not Node or not self.suspension_type(stored) or statement.value == '_' or names.contains(statement.value)):
                return None
            for index in 0..(request.children.len() - 1):
                if not self.suspension_input_call(request.children.get(index)):
                    return None
            for name in self.clause_capture_names(clause):
                captures.add(name)
            names.add(statement.value)
            seen.add(operation)
            stages.append(self.binding_stage([statement], [], request))
            actions.append(clause)
            kinds.append(stored)
        if seen.len() != handlers.len():
            return None
        for index in stages.len()..statements.len():
            if not self.suspension_input_call(statements.get(index)):
                return None
        let initial = stages.get(0).request
        let reference = initial.children.get(initial.children.len() - 1)
        let contract = match self.effect_operation(reference):
            Ok(signature) => signature
            Err(_) => None
        if contract is not Signature:
            return None
        let _ = kinds.pop()
        let remainder = self.suspension_remainder(wrapped, statements, stages.len() - 1)
        let suspension = EffectSuspension(routine, contract, initial, cleanup, prefix, prefix, outside, remainder, kinds, None)
        suspension.stages := stages
        suspension.stage_clauses := actions
        let shared: list[string] = []
        for name in captures:
            shared.append(name)
        shared.sort()
        suspension.stage_captures := shared
        return suspension

    fn count_effect_requests(self, commands: list[Node], operation: string) -> int64:
        let count: int64 = 0
        for node in commands:
            if node.kind == 'HandleExpression' and node.children.len() == 2 and node.children.get(0).kind == 'EffectBranch':
                continue
            if node.kind == 'PerformExpression' and self.effect_key(node.children.get(node.children.len() - 1)) == operation:
                count += 1
            count += self.count_effect_requests(node.children, operation)
        return count

    # The inner clause already owns the result. On an abort, forward it
    # through the pending clauses without executing their post-resume code.
    # Ordinary return unwinding still runs their finally and releases locals.
    fn unwind_staged_abort(self, result: Operand) -> Result[None, CodegenError]:
        let stop = self.output(`load i1, ptr {self.staged_abort}`)
        let label = self.next_label()
        self.lines.append(`    br i1 {stop}, label %staged_abort{label}, label %staged_resume{label}`)
        self.lines.append(`staged_abort{label}:`)
        try self.emit_return_value(result)
        self.lines.append(`staged_resume{label}:`)
        return Ok(None)

    fn save_suspension_value(self, frame: string, shape: string, index: int64, value: Operand) -> None:
        let slot = self.output(`getelementptr inbounds {shape}, ptr {frame}, i32 0, i32 {index}`)
        self.lines.append(`    store {self.layouts.payload_type(value.kind)} {value.value}, ptr {slot}`)

    fn bind_suspension_values(self, frame: string, shape: string, kinds: list[string], bindings: list[Node], offset: int64 = 0) -> None:
        for index in 0..bindings.len():
            let kind = kinds.get(index + offset)
            let address = self.output(`getelementptr inbounds {shape}, ptr {frame}, i32 0, i32 {index + offset}`)
            let value = self.output(`load {self.layouts.payload_type(kind)}, ptr {address}`)
            self.bind(bindings.get(index).value, Operand { kind: kind, value: value })

    # Two successive partial handlers retain two independent scopes.
    # Combine their pending finalizers on discard, but on completion run
    # each finalizer immediately before its own post-handle statements.
    fn nested_delegated_scope(self, statements: list[Node], routine: Signature, subject: Node,
                              prefix: list[Node], binding: Node, call: Node, clause: Node, placeholders: list[string]) -> list[Node]:
        let supplied = call.children.get(0)
        let action = clause.children.get(0)
        if (supplied.kind != 'Identifier' or binding.kind != 'VariableDeclaration' or clause.children.get(2).children.len() != 0 or
            action.kind != 'TryStatement' or action.children.len() != 2 or action.children.get(1).kind != 'FinallyClause' or
            prefix.len() + 2 > statements.len() or routine.parameter_index(call.value) >= 0):
            return statements
        let index = routine.parameter_index(supplied.value)
        let entry = self.signatures.get(qualified(self.scope, call.value))
        let answer = self.delegated_answer(action.children.get(0).children)
        if (index < 0 or entry is not Signature or entry.module_name != self.scope or entry.parameters.len() != 1 or
            entry.return_type != routine.return_type or self.has_precondition(entry) or answer is not Node or
            not self.stage_literal(answer, {})):
            return statements
        # Do not recursively expand arbitrary call chains. The child here
        # must directly invoke the supplied callback, with no arguments.
        let direct = false
        for step in entry.body:
            if step.kind == 'VariableDeclaration' and step.children.len() > 0:
                let item = step.children.get(step.children.len() - 1)
                if item.kind == 'HandleExpression':
                    let invoked = item.children.get(0)
                    if (invoked.kind != 'CallExpression' or invoked.children.len() != 0 or
                        invoked.value != entry.parameters.get(0).value):
                        return statements
                    direct := true
        if not direct:
            return statements
        let invocation = Node(call.kind, call.value, call.token, [subject.children.get(index)])
        let child = self.delegated_scope(entry.body, entry, invocation, placeholders)
        let group = child.get(child.len() - 1)
        if group.kind != 'EffectBoundTry' or group.children.len() != 3:
            return statements
        let parent_names: set[string] = {}
        for param in routine.parameters:
            parent_names.add(param.value)
        for step in prefix:
            parent_names.add(step.value)
        let outer: list[Node] = [...prefix]
        for position in 0..(child.len() - 1):
            let step = child.get(position)
            if parent_names.contains(step.value):
                return statements
            outer.append(step)
        let body = group.children.get(0)
        let cleanup = group.children.get(1)
        let tail = group.children.get(2).children
        let last = tail.get(tail.len() - 1)
        if (last.kind != 'ReturnStatement' or last.children.len() != 1 or last.children.get(0).kind != 'Identifier' or
            last.children.get(0).value != binding.value):
            return statements
        let operation = self.effect_key(clause.children.get(1))
        if self.count_effect_requests(body.children, operation) != 1:
            return statements
        let commands: list[Node] = []
        let found = false
        for step in body.children:
            if step.kind != 'VariableDeclaration' or step.children.len() == 0 or parent_names.contains(step.value):
                return statements
            let value = step.children.get(step.children.len() - 1)
            if value.kind == 'PerformExpression' and value.children.len() == 1 and self.effect_key(value.children.get(0)) == operation:
                if self.node_kind(value) != self.node_kind(answer):
                    return statements
                let parts: list[Node] = [...step.children]
                parts.set(parts.len() - 1, answer)
                commands.append(Node(step.kind, step.value, step.token, parts))
                found := true
            else:
                if not found and not self.suspension_input_call(value):
                    return statements
                commands.append(step)
        if not found:
            return statements
        let finalizer = action.children.get(1)
        let pending = Node(cleanup.kind, '', cleanup.token, [...cleanup.children, ...finalizer.children])
        let after: list[Node] = []
        for position in 0..(tail.len() - 1):
            after.append(tail.get(position))
        after.append(Node('EffectCleanup', '', finalizer.token, finalizer.children))
        for position in (prefix.len() + 1)..statements.len():
            after.append(statements.get(position))
        let block = Node(body.kind, '', body.token, commands)
        let suffix = Node(body.kind, '', body.token, after)
        outer.append(Node(group.kind, '', group.token, [block, pending, suffix, cleanup]))
        return outer

    fn provider_body_suspension(self, node: Node, clause: Node, kind: string, provider: ScalarFunction,
                                entry: Signature, placeholders: list[string]) -> Result[Operand, CodegenError]:
        let subject = node.children.get(0)
        let statements = entry.body
        let wrapped: Option[Node] = None
        let cleanup: list[Node] = []
        let outer = statements.get(statements.len() - 1)
        let outside: int64 = 0
        let identity = provider.effect_key(clause.children.get(clause.children.len() - 2))
        if provider.suspension_enclosed_by(statements, outer, identity):
            let enclosing: list[Node] = []
            for position in 0..(statements.len() - 1):
                let step = statements.get(position)
                if step.kind not in ['VariableDeclaration', 'ConstantDeclaration']:
                    return Err(unsupported(step))
                enclosing.append(step)
            outside := enclosing.len()
            wrapped := outer
            cleanup := outer.children.get(1).children
            statements := [...enclosing, ...outer.children.get(0).children]
        if wrapped is None and provider.scope == self.scope:
            statements := self.terminal_handler_body(statements, entry, subject)
            # The concrete provider knows the substituted type of a
            # callback's result and the frame layout used by its cleanup.
            let supplied: list[Node] = []
            for arg in subject.children:
                if arg.kind != 'TypeArguments' and arg.kind == 'Identifier' and self.local_or_global(arg.value) is None:
                    supplied.append(arg)
            if supplied.len() == entry.parameters.len():
                let invocation = Node(subject.kind, subject.value, subject.token, supplied)
                let concrete = Signature(entry.name, entry.token, entry.parameters, entry.parameter_types,
                                         entry.return_type, entry.body, GenericParameters())
                let scoped = provider.delegated_scope(statements, concrete, invocation, placeholders)
                let envelope = scoped.get(scoped.len() - 1)
                if envelope.kind == 'EffectBoundTry':
                    let active: list[Node] = []
                    outside := scoped.len() - 1
                    for index in 0..outside:
                        active.append(scoped.get(index))
                    wrapped := envelope
                    cleanup := envelope.children.get(1).children
                    statements := [...active, ...envelope.children.get(0).children]
        statements := provider.expose_forwarded_requests(statements, entry)
        let prefix: list[Node] = []
        let saved: list[Node] = []
        let kinds = entry.parameter_types.clone()
        let names: set[string] = {}
        for parameter in entry.parameters:
            names.add(parameter.value)
        let target = clause.children.get(clause.children.len() - 2)
        let operation = self.effect_key(target)
        # Resolve explicit fields and implicit defaults in the provider's
        # annotation table after substituting its concrete generic arguments.
        statements := provider.expose_record_requests(statements, operation, placeholders)
        let requests = provider.count_effect_requests(statements, operation)
        if requests > 1 and wrapped is None and node.children.len() == 2 and statements.len() > 0:
            let start = statements.get(0)
            if start.kind in ['VariableDeclaration', 'ConstantDeclaration'] and start.children.len() > 0:
                let first_request = provider.aggregate_stage_request(start.children.get(start.children.len() - 1), names)
                if first_request is Node:
                    let contract = try self.effect_operation(target)
                    let frame = EffectSuspension(entry, contract, first_request, [], [], [], 0, statements, kinds, None)
                    if provider.plan_binding_stages(frame, operation, requests, names):
                        return self.emit_suspension(node, clause, kind, frame, provider=provider)
        for statement in statements:
            if statement.kind == 'CallExpression' and statement.value == 'print' and provider.plain_effect_print(statement):
                prefix.append(statement)
                continue
            if statement.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or statement.children.len() == 0:
                break
            let value = statement.children.get(statement.children.len() - 1)
            if value.kind == 'PerformExpression':
                break
            let stored = provider.node_kind(statement)
            if (statement.value == '_' or names.contains(statement.value) or not provider.suspension_type(stored)
                or not provider.suspension_prefix_expression(value)):
                return Err(unsupported(statement))
            names.add(statement.value)
            saved.append(statement)
            prefix.append(statement)
            kinds.append(stored)
        if prefix.len() == statements.len():
            return Err(unsupported(clause))
        let first = statements.get(prefix.len())
        let request = first
        if first.kind in ['ReturnStatement', 'VariableDeclaration', 'ConstantDeclaration'] and first.children.len() > 0:
            request := first.children.get(first.children.len() - 1)
        if request.kind != 'PerformExpression':
            return Err(unsupported(clause))
        if (provider.effect_key(request.children.get(request.children.len() - 1)) != operation or
            requests != 1 or
            provider.count_effect_requests(cleanup, operation) != 0):
            return Err(unsupported(clause))
        for index in 0..(request.children.len() - 1):
            if not provider.suspension_input_call(request.children.get(index)):
                return Err(unsupported(request))
        let contract = try self.effect_operation(target)
        let remainder = provider.suspension_remainder(wrapped, statements, prefix.len())
        let frame = EffectSuspension(entry, contract, request, cleanup, prefix, saved, outside, remainder, kinds, None)
        return self.emit_suspension(node, clause, kind, frame, provider=provider)

    # Repeated resumes of a partial handler re-enter its unhandled
    # operation independently. Frame bindings must own earlier results
    # while later answers are explored, including managed object aliases.
    fn repeated_callback_requests(self, routine: Signature, subject: Node, call: Node, clause: Node,
                                  placeholders: list[string]) -> list[Node]:
        let position = routine.parameter_index(call.value)
        let count = clause.children.len() - 2
        if (position < 0 or subject.children.len() != routine.parameters.len() or call.children.len() > 1 or
            clause.children.get(count + 1).children.len() != 0):
            return []
        let supplied = subject.children.get(position)
        if supplied.kind != 'Identifier' or self.local_or_global(supplied.value) is StorageSlot:
            return []
        let entry = self.signatures.get(qualified(self.scope, supplied.value))
        if (entry is not Signature or entry.module_name != self.scope or entry.return_type != routine.return_type or
            entry.parameters.len() != call.children.len() or entry.asynchronous or entry.measure_group != '' or
            entry.generics.names.len() != 0 or self.has_precondition(entry)):
            return []
        if entry.parameters.len() == 0 and entry.body.len() == 1 and entry.body.get(0).kind == 'TryStatement':
            return self.repeated_protected_calls(entry, clause, placeholders)
        if entry.body.len() != 3:
            return []
        let first = entry.body.get(0)
        let second = entry.body.get(1)
        let end = entry.body.get(2)
        for step in [first, second]:
            if step.kind != 'VariableDeclaration' or step.children.len() == 0:
                return []
            let value = step.children.get(step.children.len() - 1)
            if value.kind != 'PerformExpression' or value.children.len() != 1:
                return []
        let initial = first.children.get(first.children.len() - 1)
        let next = second.children.get(second.children.len() - 1)
        let operation = self.effect_key(clause.children.get(count))
        if (self.effect_key(initial.children.get(0)) != operation or self.effect_key(next.children.get(0)) == operation or
            end.kind != 'ReturnStatement' or end.children.len() != 1 or end.children.get(0).kind != 'Identifier'):
            return []
        let finish = clause.children.get(count - 1)
        if finish.kind != 'ReturnStatement' or finish.children.len() != 1 or finish.children.get(0).kind != 'Identifier':
            return []
        let returned = end.children.get(0)
        let receiver = returned.value != second.value
        if receiver:
            if (entry.parameters.len() != 1 or returned.value != entry.parameters.get(0).value or
                call.children.get(0).kind != 'Identifier' or routine.parameter_index(call.children.get(0).value) < 0 or
                self.node_kind(call.children.get(0)) != routine.return_type):
                return []
        else if call.children.len() != 0 or self.node_kind(next) != routine.return_type:
            return []
        let selected: int64 = -1
        for index in 0..(count - 1):
            let binding = clause.children.get(index)
            if binding.kind != 'VariableDeclaration' or binding.children.len() == 0:
                return []
            let action = binding.children.get(binding.children.len() - 1)
            if action.kind != 'ResumeExpression' or action.children.len() != 1 or not self.stage_literal(action.children.get(0), {}):
                return []
            if binding.value == finish.children.get(0).value:
                selected := index
        if selected < 0:
            return []
        let steps: list[Node] = []
        let result = returned
        for index in 0..(count - 1):
            let value = self.stage_binding(next, self.node_kind(next), steps, placeholders)
            if index == selected:
                result := receiver ? call.children.get(0) : value
        steps.append(Node(finish.kind, finish.value, finish.token, [result]))
        return steps

    # A zero-argument forwarding call has no operands to replay. Splice
    # its final return into the caller's binding so each resumed copy runs
    # the caller's arithmetic before it returns to the handler.
    fn expose_sequence_wrapper(self, routine: Signature) -> list[Node]:
        if routine.body.len() != 2 or routine.parameters.len() != 0:
            return routine.body
        let binding = routine.body.get(0)
        let returned = routine.body.get(1)
        if (binding.kind != 'VariableDeclaration' or binding.children.len() == 0 or
            returned.kind != 'ReturnStatement' or returned.children.len() != 1 or not self.tail_capture_quiet(returned.children.get(0))):
            return routine.body
        let call = binding.children.get(binding.children.len() - 1)
        if call.kind != 'CallExpression' or call.children.len() != 0:
            return routine.body
        let target = self.suspension_routine(call, self.node_kind(binding))
        if (target is not Signature or target.parameters.len() != 0 or target.body.len() < 3 or target.asynchronous or
            target.measure_group != '' or target.name == routine.name or self.has_precondition(target)):
            return routine.body
        let last = target.body.get(target.body.len() - 1)
        if last.kind != 'ReturnStatement' or last.children.len() != 1 or not self.tail_capture_quiet(last.children.get(0)):
            return routine.body
        let steps: list[Node] = []
        for index in 0..(target.body.len() - 1):
            let step = target.body.get(index)
            if step.kind == 'VariableDeclaration':
                if step.value == binding.value or self.references_loop_index([returned], step.value):
                    return routine.body
            else if step.kind != 'CallExpression' or step.value != 'print' or not self.suspension_input_call(step):
                return routine.body
            steps.append(step)
        let fields: list[Node] = [...binding.children]
        fields.set(fields.len() - 1, last.children.get(0))
        steps.append(Node(binding.kind, binding.value, binding.token, fields))
        steps.append(returned)
        return steps

    # When every arm resumes, select the answer under the original
    # pattern and guard before dispatching the next operation. The arm's
    # bindings may go out of scope while the selected value stays live.
    fn forward_match_result(self, callback: Signature, clause: Node, placeholders: list[string]) -> list[Node]:
        let choice = clause.children.get(0)
        let finish = clause.children.get(1)
        if (choice.kind != 'MatchStatement' or choice.children.len() < 3 or callback.body.len() != 4 or
            finish.kind != 'ReturnStatement' or finish.children.len() != 1 or not self.stage_literal(finish.children.get(0), {})):
            return []
        let first = callback.body.get(0)
        let next = callback.body.get(1)
        let echo = callback.body.get(2)
        let returned = callback.body.get(3)
        if (first.children.len() == 0 or next.kind != 'PerformExpression' or next.children.len() != 1 or
            echo.kind != 'CallExpression' or echo.value != 'print' or echo.children.len() != 1 or
            echo.children.get(0).kind != 'Identifier' or echo.children.get(0).value != first.value or
            returned.kind != 'ReturnStatement' or returned.children.len() != 1 or not self.stage_literal(returned.children.get(0), {})):
            return []
        let request = first.children.get(first.children.len() - 1)
        let kind = self.node_kind(first)
        if (request.kind != 'PerformExpression' or request.children.len() != 1 or self.node_kind(request) != kind or
            self.effect_key(request.children.get(0)) != self.effect_key(clause.children.get(2)) or
            self.effect_key(next.children.get(0)) == self.effect_key(clause.children.get(2)) or not self.suspension_type(kind)):
            return []
        let parts = [choice.children.get(0)]
        for index in 1..choice.children.len():
            let arm = choice.children.get(index)
            let fields: list[Node] = [...arm.children]
            let action = fields.get(fields.len() - 1)
            if (action.kind != 'ResumeExpression' or action.children.len() != 1 or self.node_kind(action.children.get(0)) != kind or
                not self.suspension_input_call(action.children.get(0))):
                return []
            if index == choice.children.len() - 1 and (fields.len() != 2 or fields.get(0).kind != 'WildcardPattern'):
                return []
            fields.set(fields.len() - 1, action.children.get(0))
            parts.append(Node(arm.kind, arm.value, arm.token, fields))
        let selected = Node('MatchExpression', '@match.answer', choice.token, parts)
        let id = key(selected.kind, selected.token, selected.value)
        placeholders.append(id)
        self.kinds.set(id, Annotation { kind: selected.kind, token: selected.token, value: selected.value, inferred: kind })
        let steps: list[Node] = []
        let answer = self.stage_binding(selected, kind, steps, placeholders)
        let print_value = Node(echo.kind, echo.value, echo.token, [answer])
        return [...steps, next, print_value, finish]

    # When a partial handler copies its continuation, each forwarded
    # request holds both the current copy and the original. The former
    # closes before the next resume; both close if dispatch discards it.
    fn repeated_protected_calls(self, entry: Signature, clause: Node, placeholders: list[string]) -> list[Node]:
        let wrapped = entry.body.get(0)
        if wrapped.children.len() != 2 or wrapped.children.get(1).kind != 'FinallyClause':
            return []
        let cleanup = wrapped.children.get(1)
        let body = wrapped.children.get(0).children
        if body.len() != 3 or not self.effect_append_cleanup(cleanup.children, {}):
            return []
        let first = body.get(0)
        let next = body.get(1)
        let last = body.get(2)
        for item in [first, next]:
            if (item.kind != 'VariableDeclaration' or item.children.len() == 0 or item.value == '_' or
                self.references_loop_index(cleanup.children, item.value)):
                return []
            let request = item.children.get(item.children.len() - 1)
            if request.kind != 'PerformExpression' or request.children.len() != 1:
                return []
        let count = clause.children.len() - 2
        let target = self.effect_key(clause.children.get(count))
        let initial = first.children.get(first.children.len() - 1)
        let request = next.children.get(next.children.len() - 1)
        let finish = clause.children.get(count - 1)
        for result in [last, finish]:
            if result.kind != 'ReturnStatement' or result.children.len() != 1 or not self.tail_capture_quiet(result.children.get(0)):
                return []
        if (self.effect_key(initial.children.get(0)) != target or self.effect_key(request.children.get(0)) == target or
            not self.suspension_type(self.node_kind(request)) or not self.suspension_type(entry.return_type)):
            return []
        let result = finish.children.get(0)
        let steps: list[Node] = []
        for index in 0..(count - 1):
            let binding = clause.children.get(index)
            if binding.kind != 'VariableDeclaration' or binding.children.len() == 0 or binding.value == '_':
                return []
            let action = binding.children.get(binding.children.len() - 1)
            if (action.kind != 'ResumeExpression' or action.children.len() != 1 or not self.stage_literal(action.children.get(0), {}) or
                self.node_kind(action.children.get(0)) != self.node_kind(initial)):
                return []
            if index > 0:
                for step in cleanup.children:
                    steps.append(step)
            let saved = self.stage_binding(request, self.node_kind(request), steps, placeholders)
            let merged = self.replace_lambda_parameter(last.children.get(0), first.value, action.children.get(0))
            merged := self.replace_lambda_parameter(merged, next.value, saved)
            let completed = self.stage_binding(merged, entry.return_type, steps, placeholders)
            result := self.replace_lambda_parameter(result, binding.value, completed)
        steps.append(Node(finish.kind, finish.value, finish.token, [result]))
        let block = Node('Block', '', wrapped.token, steps)
        let pending = Node(cleanup.kind, cleanup.value, cleanup.token, [...cleanup.children, ...cleanup.children])
        return [Node(wrapped.kind, wrapped.value, wrapped.token, [block, pending])]
