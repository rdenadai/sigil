    fn effect_append_stages(self, statements: list[Node], start: int64, saved: set[string],
                            operation: string) -> list[EffectAppendStage]:
        if start + 3 > statements.len():
            return []
        let finish = statements.get(statements.len() - 1)
        if finish.kind != 'ReturnStatement' or finish.children.len() != 1:
            return []
        let result = finish.children.get(0)
        let value = result.kind == 'CastExpression' ? result.children.get(0) : result
        if not self.tail_capture_quiet(value) and self.effect_list_member(value, saved, 'len', 0) is None:
            return []
        let stages: list[EffectAppendStage] = []
        for index in start..(statements.len() - 1):
            let statement = statements.get(index)
            let member = self.effect_list_member(statement, saved, 'append', 1)
            if member is not Node:
                return []
            let text = member.children.get(0)
            if text.kind != 'StringTemplate' or text.children.len() != 1:
                return []
            let request = text.children.get(0)
            if (request.kind != 'PerformExpression' or
                self.effect_key(request.children.get(request.children.len() - 1)) != operation):
                return []
            for argument in 0..(request.children.len() - 1):
                let value = request.children.get(argument)
                if (value.kind not in ['Identifier', 'IntegerLiteral', 'FloatLiteral', 'BooleanLiteral', 'CharLiteral', 'ByteLiteral'] or
                    not self.suspension_value(self.node_kind(value))):
                    return []
            stages.append(EffectAppendStage(statement, request))
        return stages

    fn effect_list_member(self, node: Node, saved: set[string], name: string, arity: int64) -> Option[Node]:
        if node.kind != 'ClassMemberAccess' or not saved.contains(node.value) or node.children.len() != 1:
            return None
        let member = node.children.get(0)
        if member.kind != 'CallExpression' or member.value != name or member.children.len() != arity:
            return None
        let info = self.kinds.get(key(member.kind, member.token, member.value))
        if info is not Annotation or info.reference_module != '@collection' or info.reference_name != 'list[string]':
            return None
        return member

    fn effect_append_cleanup(self, cleanup: list[Node], saved: set[string]) -> bool:
        for statement in cleanup:
            let info = self.kinds.get(key(statement.kind, statement.token, statement.value))
            if (statement.kind != 'CallExpression' or statement.value != 'print' or statement.children.len() != 1 or
                info is Annotation and info.reference_module != '' or self.signatures.get(qualified(self.scope, 'print')) is Signature):
                return false
            let argument = statement.children.get(0)
            let parts = argument.kind == 'StringTemplate' ? argument.children : [argument]
            for part in parts:
                if part.kind == 'Identifier' and saved.contains(part.value) and self.node_kind(part) == 'list[string]':
                    continue
                if not self.tail_capture_quiet(part):
                    return false
        return true

    fn emit_append_suspensions(self, label: string, first: EffectResumption, discard: string,
                               suspension: EffectSuspension) -> Result[None, CodegenError]:
        let last = suspension.stages.len() - 1
        let final_stage = suspension.stages.get(last)
        let final = EffectResumption { ...first, callback: `{first.callback}.{last}` }
        let tail = EffectSuspension(suspension.computation, suspension.operation, final_stage.request, suspension.cleanup,
                                    suspension.prefix, suspension.bindings, suspension.outer_prefix_count, suspension.remainder,
                                    suspension.frame_kinds, None)
        try self.emit_suspended_effect(final, discard, tail)
        for index in 0..last:
            let current = suspension.stages.get(index)
            let next = suspension.stages.get(index + 1)
            let entry = index == 0 ? first.callback : `{first.callback}.{index}`
            let callback = `{first.callback}.{index + 1}`
            try self.emit_append_stage(label, entry, callback, discard, first, suspension, current, next)
        return Ok(None)

    # The frame keeps the initial bindings alive; appends share the same list.
    # Each pending request owns its choice to consume or discard this stage.
    fn emit_append_stage(self, label: string, entry: string, callback: string, discard: string, first: EffectResumption,
                         suspension: EffectSuspension, current: EffectAppendStage, next: EffectAppendStage) -> Result[None, CodegenError]:
        let continuation = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                          self.element_types, self.native_declarations, self.global_slots)
        continuation.returns := first.returned
        continuation.effect_returns := true
        continuation.effect_handlers := '%handlers'
        continuation.effect_signal := '%signal'
        continuation.replaced_perform := current.request.token
        continuation.performed_value := first.argument
        let frame_shape = self.effect_storage_type(suspension.frame_kinds)
        let parameters = suspension.computation.parameters
        continuation.bind_suspension_values('%frame', frame_shape, suspension.frame_kinds, parameters)
        continuation.bind_suspension_values('%frame', frame_shape, suspension.frame_kinds, suspension.bindings, offset=parameters.len())
        if try continuation.statement(current.statement):
            return Err(unsupported(current.statement))

        let shape = self.effect_argument_type(suspension.operation)
        let payload = continuation.entry_slot(shape)
        try continuation.save_operation_arguments(next.request, suspension.operation, shape, payload)
        let consumed = continuation.entry_slot('i1')
        continuation.lines.append(`    store i1 false, ptr {consumed}`)
        let resumption = EffectResumption { ...first, callback: callback, handlers: '%handlers', signal: '%signal',
                                            frame: '%frame', original_used: consumed }
        let arguments = continuation.split_clause_arguments(resumption, '%handlers', payload, true)
        let returned = self.layouts.llvm_type(first.returned)
        let result = continuation.output(`call {returned} @{label}.clause({', '.join(arguments)})`)
        continuation.emit_split_discard(continuation.next_label(), consumed, discard, '%frame')
        try continuation.check_effect_abort()
        try continuation.emit_return_value(Operand { kind: first.returned, value: result })
        let argument = self.layouts.payload_type(first.argument)
        let header = `internal {returned} {entry}({argument} %answer, ptr %handlers, ptr %signal, ptr %frame)`
        self.native_declarations.set(entry, '\n'.join(continuation.defined_function(header, continuation.lines)))
        return Ok(None)

    # A straight sequence of bindings can suspend repeatedly on the same
    # operation. Keep only completed answers in a private copy of the frame
    # per resume. Calls between two bindings then run once for each branch.
    fn plan_binding_stages(self, suspension: EffectSuspension, operation: string, count: int64,
                           used: set[string]) -> bool:
        if (suspension.operation.parameter_types.len() != 0 or not self.suspension_value(suspension.operation.return_type)
            or not self.suspension_value(suspension.computation.return_type)):
            return false
        let statements = suspension.remainder
        let cursor: int64 = 0
        let stages: list[EffectAppendStage] = []
        let kinds = suspension.frame_kinds.clone()
        loop cursor < statements.len():
            let binding = statements.get(cursor)
            if (binding.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or used.contains(binding.value)
                or binding.value == '_' or not self.suspension_value(self.node_kind(binding))):
                return false
            let value = binding.children.get(binding.children.len() - 1)
            let request = value
            if value.kind == 'CoalesceExpression':
                let fallback = self.suspension_fallback(value, used)
                if fallback is not Node or fallback.kind != 'CoalesceExpression':
                    return false
                let index = suspension.computation.parameter_index(fallback.children.get(0).value)
                if index < 0 or option_part(kinds.get(index)) == '':
                    return false
                request := fallback.children.get(1)
            if (request.kind != 'PerformExpression' or request.children.len() != 1 or
                self.effect_key(request.children.get(0)) != operation):
                return false
            let body = [binding]
            if stages.len() + 1 == count:
                stages.append(EffectAppendStage(Node('BindingStage', '', binding.token, body), request))
                suspension.stages := stages
                suspension.remainder := self.suspension_remainder(None, statements, cursor)
                suspension.frame_kinds := kinds
                return true
            used.add(binding.value)
            kinds.append(self.node_kind(binding))
            cursor += 1
            loop cursor < statements.len() and statements.get(cursor).kind == 'CallExpression':
                let call = statements.get(cursor)
                if not self.suspension_input_call(call):
                    return false
                body.append(call)
                cursor += 1
            stages.append(EffectAppendStage(Node('BindingStage', '', binding.token, body), request))
        return false

    fn emit_binding_stages(self, label: string, first: EffectResumption, discard: string,
                           suspension: EffectSuspension) -> Result[None, CodegenError]:
        let saved: list[Node] = [...suspension.bindings]
        let last = suspension.stages.len() - 1
        for index in 0..last:
            let stage = suspension.stages.get(index)
            let next = suspension.stages.get(index + 1)
            let entry = index == 0 ? first.callback : `{first.callback}.{index}`
            let callback = `{first.callback}.{index + 1}`
            try self.emit_binding_stage(label, entry, callback, first, suspension, stage, next, saved)
            saved.append(stage.statement.children.get(0))
        let final = EffectResumption { ...first, callback: `{first.callback}.{last}` }
        let tail = EffectSuspension(suspension.computation, suspension.operation, suspension.stages.get(last).request,
                                   [], [], saved, 0, suspension.remainder, suspension.frame_kinds, None)
        return self.emit_suspended_effect(final, discard, tail)

    fn emit_binding_stage(self, label: string, entry: string, callback: string, first: EffectResumption,
                          suspension: EffectSuspension, current: EffectAppendStage, next: EffectAppendStage,
                          saved: list[Node]) -> Result[None, CodegenError]:
        let continuation = self.suspension_emitter(None)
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
        if try continuation.block(current.statement.children, scoped=false):
            return Err(unsupported(current.statement))
        let binding = current.statement.children.get(0)
        let slot = continuation.values.get(binding.value)
        if slot is not StorageSlot:
            return Err(unsupported(binding))
        let frame = continuation.entry_slot(shape)
        let previous = continuation.output(`load {shape}, ptr %frame`)
        continuation.lines.append(`    store {shape} {previous}, ptr {frame}`)
        continuation.save_suspension_value(frame, shape, parameters.len() + saved.len(), continuation.load_slot(slot, slot.kind))
        let consumed = continuation.entry_slot('i1')
        continuation.lines.append(`    store i1 false, ptr {consumed}`)
        let resumption = EffectResumption { ...first, callback: callback, handlers: '%handlers', signal: '%signal',
                                            frame: frame, original_used: consumed }
        let arguments = continuation.split_clause_arguments(resumption, '%handlers', 'null', true)
        let returned = self.layouts.llvm_type(first.returned)
        let next_binding = next.statement.children.get(0)
        let source = next_binding.children.get(next_binding.children.len() - 1)
        let guard = source.kind == 'CoalesceExpression'
        let selected = guard ? continuation.entry_slot(returned) : ''
        let id = continuation.next_label()
        if guard:
            let index = suspension.computation.parameter_index(source.children.get(0).value)
            continuation.emit_option_guard(suspension, index, resumption, selected, id, false)
        let result = continuation.output(`call {returned} @{label}.clause({', '.join(arguments)})`)
        if guard:
            continuation.lines.append(`    store {returned} {result}, ptr {selected}`)
            continuation.lines.append(`    br label %effect_coalesced{id}`)
            continuation.lines.append(`effect_coalesced{id}:`)
            result := continuation.output(`load {returned}, ptr {selected}`)
        try continuation.check_effect_abort()
        try continuation.emit_return_value(Operand { kind: first.returned, value: result })
        let argument = self.layouts.payload_type(first.argument)
        let header = `internal {returned} {entry}({argument} %answer, ptr %handlers, ptr %signal, ptr %frame)`
        self.native_declarations.set(entry, '\n'.join(continuation.defined_function(header, continuation.lines)))
        return Ok(None)
