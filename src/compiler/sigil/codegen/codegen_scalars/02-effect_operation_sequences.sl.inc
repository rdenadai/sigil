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
        let match_gate = next_binding.kind == 'MatchStatement'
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
            let choice = self.optional_request_pair(routine, subject, handlers)
            if choice is EffectSuspension:
                return choice
        let statements = routine.body
        let wrapped: Option[Node] = None
        let cleanup: list[Node] = []
        if statements.len() == 1 and statements.get(0).kind == 'TryStatement':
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
        let suspension = EffectSuspension(routine, contract, initial, cleanup, [], [], 0, remainder, kinds, None)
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
