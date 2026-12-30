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
        try self.emit_suspended_effect(final, discard, tail, staged=true)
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
        let arguments = continuation.split_clause_arguments(resumption, '%environment', payload, true)
        let returned = self.layouts.llvm_type(first.returned)
        let result = continuation.invoke_split(returned, `@{label}.clause`, ', '.join(arguments))
        continuation.emit_split_discard(continuation.next_label(), consumed, discard, '%frame')
        try continuation.check_effect_abort()
        try continuation.emit_return_value(Operand { kind: first.returned, value: result, owned: self.needs_storage(first.returned) })
        let argument = self.layouts.payload_type(first.argument)
        let header = `internal {returned} {entry}({argument} %answer, ptr %handlers, ptr %signal, ptr %frame, ptr %environment)`
        self.native_declarations.set(entry, '\n'.join(continuation.defined_function(header, continuation.lines)))
        return Ok(None)

    # A private frame holds completed answers. Intervening calls run once
    # in each branch before the next binding suspends.
    fn plan_binding_stages(self, suspension: EffectSuspension, operation: string, count: int64,
                           used: set[string], direct: set[string] = {}) -> bool:
        if suspension.operation.return_type == 'none':
            return self.plan_unit_requests(suspension, operation, count)
        if (not self.suspension_type(suspension.operation.return_type)
            or (suspension.computation.return_type != 'none' and not self.suspension_type(suspension.computation.return_type))):
            return false
        let statements = suspension.remainder
        if statements.len() == 1 and statements.get(0).kind == 'ReturnStatement':
            return self.plan_operand_stages(suspension, operation, count, statements.get(0))
        let cursor: int64 = 0
        let stages: list[EffectAppendStage] = []
        let kinds = suspension.frame_kinds.clone()
        loop cursor < statements.len():
            let binding = statements.get(cursor)
            # A final return needs no extra frame slot. Its expression
            # still reads the saved locals of the previous stages.
            if (binding.kind == 'ReturnStatement' and binding.children.len() == 1 and
                cursor + 1 == statements.len() and stages.len() + 1 == count):
                let inputs: list[Node] = []
                let request = self.first_effect_suspension(binding.children.get(0), used)
                if request is None:
                    let split = self.capture_expression_prefix(binding, binding.children.get(0), inputs, kinds)
                    if split is not EffectAppendStage:
                        return false
                    binding := split.statement
                    request := split.request
                if (request is not Node or request.children.len() != suspension.operation.parameter_types.len() + 1 or
                    self.effect_key(request.children.get(request.children.len() - 1)) != operation or
                    self.count_effect_requests([binding], operation) != 1):
                    return false
                for index in 0..(request.children.len() - 1):
                    if not self.suspension_input_call(request.children.get(index)):
                        return false
                stages.append(self.binding_stage([binding], inputs, request))
                suspension.stages := stages
                suspension.remainder := [binding]
                suspension.frame_kinds := kinds
                return true
            if (binding.kind == 'MatchStatement' and binding.value in ['@match.gated', '@match.action'] and
                kinds.len() > 0 and kinds.get(kinds.len() - 1) == 'bool'):
                let selected = self.gated_request(binding)
                if (selected is not Node or selected.children.len() != 1 or self.effect_key(selected.children.get(0)) != operation or
                    self.count_effect_requests([binding], operation) != 1):
                    return false
                if stages.len() + 1 < count:
                    # Compute the next snapshot and gate only after the
                    # current arm has completed for this resumed branch.
                    let body = [binding]
                    cursor += 1
                    loop cursor < statements.len():
                        let step = statements.get(cursor)
                        if step.kind == 'CallExpression' and step.value == 'print' and self.suspension_input_call(step):
                            body.append(step)
                            cursor += 1
                            continue
                        if step.kind != 'VariableDeclaration' or step.children.len() == 0:
                            break
                        let value = step.children.get(step.children.len() - 1)
                        if not self.suspension_prefix_expression(value):
                            break
                        let stored = self.node_kind(step)
                        if used.contains(step.value) or step.value == '_' or not self.suspension_type(stored):
                            return false
                        used.add(step.value)
                        kinds.append(stored)
                        body.append(step)
                        cursor += 1
                    stages.append(self.binding_stage(body, [], selected))
                    continue
                stages.append(self.binding_stage([binding], [], selected))
                suspension.stages := stages
                suspension.remainder := self.suspension_remainder(None, statements, cursor)
                suspension.frame_kinds := kinds
                return true
            if (binding.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or used.contains(binding.value)
                or binding.value == '_' or not self.suspension_type(self.node_kind(binding))):
                return false
            let value = binding.children.get(binding.children.len() - 1)
            let request = value
            let inputs: list[Node] = []
            if value.kind == 'CoalesceExpression':
                let fallback = self.suspension_fallback(value, used)
                if fallback is not Node or fallback.kind != 'CoalesceExpression':
                    return false
                let index = suspension.computation.parameter_index(fallback.children.get(0).value)
                if index < 0 or option_part(kinds.get(index)) == '':
                    return false
                request := fallback.children.get(1)
            else if cursor == 0:
                # The first prefix is already held by the entry frame.
                request := suspension.request
            else if value.kind != 'PerformExpression':
                let aggregate = self.aggregate_stage_request(value, used)
                if aggregate is Node:
                    request := aggregate
                else:
                    let split = self.capture_expression_prefix(binding, value, inputs, kinds)
                    if split is not EffectAppendStage:
                        return false
                    binding := split.statement
                    request := split.request
            if (request.kind != 'PerformExpression' or request.children.len() != suspension.operation.parameter_types.len() + 1 or
                self.effect_key(request.children.get(request.children.len() - 1)) != operation):
                return false
            for index in 0..(request.children.len() - 1):
                if not self.suspension_input_call(request.children.get(index)):
                    return false
            if self.count_effect_requests([binding], operation) != 1:
                return false
            let body = [binding]
            if stages.len() + 1 == count:
                stages.append(self.binding_stage(body, inputs, request))
                suspension.stages := stages
                suspension.remainder := self.suspension_remainder(None, statements, cursor, replacement=binding)
                suspension.frame_kinds := kinds
                return true
            used.add(binding.value)
            kinds.append(self.node_kind(binding))
            cursor += 1
            loop cursor < statements.len():
                let step = statements.get(cursor)
                if step.kind in ['VariableDeclaration', 'ConstantDeclaration'] and step.children.len() > 0:
                    let initializer = step.children.get(step.children.len() - 1)
                    if (not self.suspension_input_call(initializer) and
                        (suspension.cleanup.len() != 0 or not self.intervening_operation(initializer, operation))):
                        break
                    let stored = self.node_kind(step)
                    if used.contains(step.value) or step.value == '_' or not self.suspension_type(stored):
                        return false
                    kinds.append(stored)
                    used.add(step.value)
                else if (not self.suspension_prefix_perform(step, direct) and
                         (step.kind != 'ForStatement' or not self.suspension_quiet_statement(step, used, false)) and
                         (step.kind != 'AssignmentExpression' or not self.suspension_quiet_statement(step, used, false)) and
                         (step.kind != 'TryStatement' or step.value != '@effect.prepare') and
                         not self.staged_append(step, used) and not self.matrix_stage(step, 'set') and
                         (step.kind != 'MatchStatement' or not self.quiet_print_match(step)) and
                         (suspension.cleanup.len() != 0 or not self.intervening_operation(step, operation)) and
                         (step.kind != 'CallExpression' or not self.suspension_input_call(step))):
                    break
                body.append(step)
                cursor += 1
            stages.append(self.binding_stage(body, inputs, request))
        return false

    # Callbacks between stages inherit the enclosing handler chain.
    # Keep a different operation in that callback, once per resumed path,
    # and snapshot its result before dispatching the next local request.
    fn intervening_operation(self, node: Node, operation: string) -> bool:
        if node.kind != 'PerformExpression':
            return false
        let count = node.children.len() - 1
        if self.effect_key(node.children.get(count)) == operation:
            return false
        for index in 0..count:
            if not self.suspension_input_call(node.children.get(index)):
                return false
        return true

    fn binding_stage(self, body: list[Node], inputs: list[Node], request: Node) -> EffectAppendStage:
        let statements = Node('Block', '', request.token, body)
        let values = Node('StageInputs', '', request.token, inputs)
        return EffectAppendStage(Node('BindingStage', '', request.token, [statements, values]), request)

    # When all operands suspend, each operand except the last contributes a
    # synthetic binding. The final callback evaluates the original expression
    # against those retained operands and its own answer.
    fn plan_operand_stages(self, suspension: EffectSuspension, operation: string, count: int64, returned: Node) -> bool:
        let expression = returned.children.get(0)
        if expression.kind not in ['BinaryExpression', 'CallExpression'] or expression.children.len() != count:
            return false
        if expression.kind == 'CallExpression':
            let target = self.signatures.get(qualified(self.scope, expression.value))
            if target is not Signature or user_effects(target) or target.asynchronous:
                return false
        let parts: list[Node] = []
        for index in 0..count:
            let request = expression.children.get(index)
            if (request.kind != 'PerformExpression' or request.children.len() != 1 or
                self.effect_key(request.children.get(0)) != operation):
                return false
            let name = `@suspended.answer.{index}`
            let input = Node('SuspensionInput', name, request.token, [request])
            suspension.stages.append(self.binding_stage([input], [], request))
            if index + 1 == count:
                parts.append(request)
            else:
                parts.append(Node('Identifier', name, request.token, []))
                suspension.frame_kinds.append(suspension.operation.return_type)
        let result = Node(expression.kind, expression.value, expression.token, parts)
        suspension.remainder := [Node(returned.kind, returned.value, returned.token, [result])]
        return true

    # Junctions evaluate their members before dispatch. Traversing an
    # aggregate is safe when earlier children are literal data or immutable
    # frame values. Calls that must run before suspension use captured inputs.
    fn aggregate_stage_request(self, node: Node, saved: set[string]) -> Option[Node]:
        if node.kind == 'PerformExpression':
            return node
        if node.kind == 'ClassMemberAccess':
            let info = self.kinds.get(key(node.kind, node.token, node.value))
            if info is not Annotation or info.reference_module not in ['@static-receiver', '@bound-static']:
                return None
        else if node.kind not in ['CallExpression', 'ListLiteral', 'ArrayLiteral', 'TupleLiteral', 'JunctionLiteral', 'StringTemplate']:
            return None
        for child in node.children:
            if self.stage_literal(child, saved):
                continue
            return self.aggregate_stage_request(child, saved)
        return None

    fn suspended_payload(self, operation: Signature, shape: string) -> string:
        let arguments = self.entry_slot(shape)
        for index in 0..operation.parameter_types.len():
            let parameter = operation.parameter_types.get(index)
            if self.needs_storage(parameter):
                let address = self.output(`getelementptr inbounds {shape}, ptr {arguments}, i32 0, i32 {index}`)
                self.lines.append(`    store {self.layouts.payload_type(parameter)} zeroinitializer, ptr {address}`)
                self.managed_slots.append(StorageSlot { kind: parameter, address: address })
        return arguments

    # In a feedback loop the answer is the entire state for the next
    # iteration. Keep a branch-local countdown instead of unrolling it.
    fn feedback_stage(self, computation: Signature, statements: list[Node], operation: string) -> Option[EffectAppendStage]:
        if (computation.parameters.len() != 1 or statements.len() != 3 or
            computation.parameter_types.get(0) != computation.return_type):
            return None
        let initial = statements.get(0)
        let repeat_loop = statements.get(1)
        let returned = statements.get(2)
        if (initial.kind != 'VariableDeclaration' or repeat_loop.kind != 'ForStatement' or
            returned.kind != 'ReturnStatement' or returned.children.len() != 1 or
            returned.children.get(0).kind != 'Identifier' or returned.children.get(0).value != initial.value or
            self.node_kind(initial) != computation.return_type):
            return None
        let initializer = initial.children.get(initial.children.len() - 1)
        let bindings = repeat_loop.children.get(0).children
        let source = repeat_loop.children.get(1)
        let body = repeat_loop.children.get(2).children
        if (initializer.kind != 'Identifier' or initializer.value != computation.parameters.get(0).value or
            bindings.len() != 1 or bindings.get(0).kind != 'IdentifierPattern' or bindings.get(0).value == initial.value or
            source.kind != 'CallExpression' or not self.inline_range(source) or source.children.len() != 1 or
            source.children.get(0).kind != 'IntegerLiteral' or body.len() != 1):
            return None
        let limit = source.children.get(0).value
        if not self.positive_loop_count(limit):
            return None
        let step = body.get(0)
        if (step.kind != 'AssignmentExpression' or step.token.value != ':=' or step.children.get(0).kind != 'Identifier' or
            step.children.get(0).value != initial.value):
            return None
        let request = step.children.get(1)
        if (request.kind != 'PerformExpression' or request.children.len() != 2 or
            request.children.get(0).kind != 'Identifier' or request.children.get(0).value != initial.value or
            self.effect_key(request.children.get(1)) != operation):
            return None
        return EffectAppendStage(Node('FeedbackStage', limit, step.token, []), request)

    fn handle_feedback_stage(self, node: Node, clause: Node, kind: string, computation: Signature,
                             operation: Signature, feedback: EffectAppendStage) -> Result[Operand, CodegenError]:
        if operation.return_type != kind or operation.parameter_types.len() != 1 or operation.parameter_types.get(0) != kind:
            return Err(unsupported(clause))
        let initial = computation.body.get(0)
        let suspension = EffectSuspension(computation, operation, feedback.request, [], [initial], [initial], 0,
                                          [computation.body.get(2)], [kind, kind, 'int64'], None)
        suspension.stages := [feedback]
        return self.emit_suspension(node, clause, kind, suspension)

    fn emit_feedback_stage(self, label: string, first: EffectResumption, discard: string,
                           suspension: EffectSuspension, clause: Node) -> Result[EffectResumption, CodegenError]:
        let dispatch = try self.feedback_dispatch(label, first, clause, suspension, discard)
        let stage = suspension.stages.get(0).statement
        let kinds = suspension.frame_kinds
        let layout = self.effect_storage_type(kinds)
        let counter = kinds.len() - 1
        self.save_suspension_value(first.frame, layout, counter, Operand { kind: 'int64', value: stage.value })
        let continuation = self.suspension_emitter(None)
        continuation.returns := first.returned
        continuation.effect_returns := true
        continuation.effect_handlers := '%handlers'
        continuation.effect_signal := '%signal'
        let predicate = stage.kind == 'GuardFeedback'
        let fold = stage.children.len() != 0
        let receiver_loop = fold and suspension.bindings.len() == 0
        let arity = suspension.computation.parameters.len()
        let answer = Operand { kind: first.argument, value: '%answer' }
        if fold:
            continuation.replaced_perform := suspension.request.token
            continuation.performed_value := first.argument
            continuation.bind_suspension_values('%frame', layout, kinds, suspension.computation.parameters)
            continuation.bind_suspension_values('%frame', layout, kinds, suspension.bindings, offset=arity)
            if predicate:
                continuation.lines.append('    br i1 %answer, label %advance_counter, label %counter_checked')
                continuation.lines.append('advance_counter:')
            if try continuation.block_with_frame_inputs(stage.children, suspension.bindings, kinds, arity):
                return Err(unsupported(stage))
            if predicate:
                continuation.lines.append('    br label %counter_checked')
                continuation.lines.append('counter_checked:')
            if not receiver_loop:
                let slot = continuation.values.get(suspension.bindings.get(0).value)
                if slot is not StorageSlot:
                    return Err(unsupported(stage))
                answer := continuation.load_slot(slot, slot.kind)
        let offset = continuation.output(`getelementptr inbounds {layout}, ptr %frame, i32 0, i32 {counter}`)
        let remaining = continuation.output(`load i64, ptr {offset}`)
        let final_answer = continuation.output(`icmp eq i64 {remaining}, 1`)
        if predicate:
            final_answer := continuation.output(`select i1 %answer, i1 {final_answer}, i1 true`)
        continuation.lines.append(`    br i1 {final_answer}, label %done, label %again`)
        continuation.lines.append('done:')
        if receiver_loop or predicate:
            let finished = try continuation.expression(suspension.remainder.get(0).children.get(0))
            if try continuation.block(suspension.cleanup, scoped=true):
                return Err(unsupported(stage))
            try continuation.emit_return_value(finished)
        else:
            if try continuation.block(suspension.cleanup, scoped=true):
                return Err(unsupported(stage))
            try continuation.emit_return_value(answer)
        continuation.lines.append('again:')
        let next = dispatch ? '%frame' : continuation.entry_slot(layout)
        if not dispatch and fold and arity != 0:
            let previous = continuation.output(`load {layout}, ptr %frame`)
            continuation.lines.append(`    store {layout} {previous}, ptr {next}`)
        let fewer = continuation.output(`sub i64 {remaining}, 1`)
        continuation.save_suspension_value(next, layout, counter, Operand { kind: 'int64', value: fewer })
        if fold and not receiver_loop:
            continuation.save_suspension_value(next, layout, arity, answer)
            for index in (arity + 1)..counter:
                let source = suspension.bindings.get(index - arity).children.get(0)
                let value = try continuation.convert(try continuation.expression(source), kinds.get(index), source)
                continuation.save_suspension_value(next, layout, index, value)
        let consumed = dispatch ? '%request' : continuation.entry_slot('i1')
        continuation.lines.append(`    store i1 false, ptr {consumed}`)
        let resumption = EffectResumption { ...first, handlers: '%handlers', signal: '%signal', frame: next, original_used: consumed }
        let shape = self.effect_argument_type(suspension.operation)
        let payload = continuation.entry_slot(shape)
        if not fold:
            continuation.save_suspension_value(payload, shape, 0, answer)
        let arguments = continuation.split_clause_arguments(resumption, '%environment', payload, true)
        let ty = self.layouts.llvm_type(first.returned)
        let clause_label = dispatch ? `{label}.step` : label
        let result = continuation.output(`call {ty} @{clause_label}.clause({', '.join(arguments)})`)
        if suspension.cleanup.len() != 0:
            if dispatch:
                let flag = continuation.output('getelementptr inbounds i1, ptr %request, i32 1')
                let again = continuation.output(`load i1, ptr {flag}`)
                continuation.lines.append(`    br i1 {again}, label %skip_discard, label %discard`)
                continuation.lines.append('discard:')
            continuation.emit_split_discard(continuation.next_label(), consumed, discard, next)
            if dispatch:
                continuation.lines.append('    br label %skip_discard')
                continuation.lines.append('skip_discard:')
        try continuation.check_effect_abort()
        try continuation.emit_return_value(Operand { kind: first.returned, value: result, owned: self.needs_storage(first.returned) })
        let arg = self.layouts.payload_type(first.argument)
        let pointer = dispatch ? `{first.callback}.step` : first.callback
        let request = dispatch ? ', ptr %request' : ''
        let header = `internal {ty} {pointer}({arg} %answer, ptr %handlers, ptr %signal, ptr %frame, ptr %environment{request})`
        self.native_declarations.set(pointer, '\n'.join(continuation.defined_function(header, continuation.lines)))
        let discarded = self.suspension_emitter(None)
        discarded.returns := 'none'
        if try discarded.block(suspension.cleanup, scoped=true):
            return Err(unsupported(stage))
        try discarded.emit_return_value(Operand { kind: 'none', value: '0' })
        self.native_declarations.set(discard, '\n'.join(discarded.defined_function(`internal void {discard}(ptr %frame)`, discarded.lines)))
        return Ok(first)

    fn positive_loop_count(self, limit: string) -> bool:
        if limit == '' or limit.len() > 18:
            return false
        for letter in limit:
            if letter < c'0' or letter > c'9':
                return false
        return int64(limit) != 0

    # A loop-carried scalar and the operands preceding its request belong
    # to a single iteration. Later iterations must not replay this prefix.
    fn handle_fold_stage(self, node: Node, clause: Node, kind: string, computation: Signature,
                         operation: Signature, operation_key: string, statements: list[Node],
                         cleanup: list[Node], dynamic_limit: string = '') -> Result[Operand, CodegenError]:
        let initial = statements.get(0)
        let repeat_loop = statements.get(1)
        let returned = statements.get(2)
        for statement in cleanup:
            if (statement.kind != 'CallExpression' or statement.value != 'print' or statement.children.len() != 1 or
                statement.children.get(0).kind != 'StringLiteral'):
                return Err(unsupported(statement))
        if (initial.kind != 'VariableDeclaration' or repeat_loop.kind != 'ForStatement' or
            returned.kind != 'ReturnStatement' or returned.children.len() != 1 or
            returned.children.get(0).kind != 'Identifier' or returned.children.get(0).value != initial.value or
            self.node_kind(initial) != kind or not self.suspension_value(kind) or not self.suspension_value(operation.return_type) or
            operation.parameter_types.len() != 0 or not self.suspension_input_call(initial)):
            return Err(unsupported(clause))
        let bindings = repeat_loop.children.get(0).children
        let source = repeat_loop.children.get(1)
        let body = repeat_loop.children.get(2).children
        if (bindings.len() != 1 or bindings.get(0).kind != 'IdentifierPattern' or bindings.get(0).value == initial.value or
            source.kind != 'RangeExpression' or source.value != '..' or source.children.len() != 2 or
            source.children.get(0).kind != 'IntegerLiteral' or source.children.get(1).kind not in ['IntegerLiteral', 'Identifier'] or
            body.len() not in [1, 2] or self.count_effect_requests(body, operation_key) != 1 or
            self.references_loop_index(body, bindings.get(0).value)):
            return Err(unsupported(clause))
        let limit = dynamic_limit
        if limit == '':
            if source.children.get(1).kind == 'Identifier':
                return self.runtime_fold_limit(node, clause, kind, computation, operation, operation_key, statements, cleanup, source)
            let start = source.children.get(0).value
            let end = source.children.get(1).value
            if ((start != '0' and not self.positive_loop_count(start)) or (end != '0' and not self.positive_loop_count(end))):
                return Err(unsupported(source))
            let distance = int64(end) - int64(start)
            if distance == 0:
                # The body cannot request the operation. Keep argument evaluation,
                # entry contracts, normal return and cleanup in the original call.
                let previous = self.effect_signal
                if previous == 'null':
                    self.effect_signal := self.entry_slot('ptr')
                    self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
                let result = try self.expression(node.children.get(0))
                self.effect_signal := previous
                return Ok(result)
            limit := distance > 0 ? `{distance}` : `{-distance}`
        if body.len() == 1:
            # The accumulator is already a per-iteration snapshot. A direct
            # assignment can therefore use the same continuation as a fold
            # with a separate local for the answer.
            let step = body.get(0)
            if (step.kind != 'AssignmentExpression' or step.token.value != ':=' or
                step.children.get(0).kind != 'Identifier' or step.children.get(0).value != initial.value):
                return Err(unsupported(step))
            let names: set[string] = {}
            names.add(initial.value)
            let request = self.first_effect_suspension(step.children.get(1), names)
            if request is not Node or request.children.len() != 1:
                return Err(unsupported(step))
            let frame = EffectSuspension(computation, operation, request, cleanup, [initial], [initial], 0,
                                         [returned], [...computation.parameter_types, kind, 'int64'], None)
            let stage = Node('FeedbackStage', limit, source.token, [step])
            frame.stages := [EffectAppendStage(stage, request)]
            return self.emit_suspension(node, clause, kind, frame)
        let item = body.get(0)
        let update = body.get(1)
        if (item.kind != 'VariableDeclaration' or item.value == initial.value or not self.suspension_value(self.node_kind(item)) or
            update.kind != 'AssignmentExpression' or update.token.value != ':=' or update.children.get(0).kind != 'Identifier' or
            update.children.get(0).value != initial.value or not self.suspension_input_call(update.children.get(1))):
            return Err(unsupported(clause))
        let saved = [initial]
        let kinds = [kind]
        let expression = item.children.get(item.children.len() - 1)
        let split = self.capture_expression_prefix(item, expression, saved, kinds)
        if split is not EffectAppendStage or self.effect_key(split.request.children.get(0)) != operation_key:
            return Err(unsupported(clause))
        for stored in kinds:
            if not self.suspension_value(stored):
                return Err(unsupported(clause))
        kinds.append('int64')
        let suspension = EffectSuspension(computation, operation, split.request, cleanup, [initial], saved, 0, [returned],
                                          [...computation.parameter_types, ...kinds], None)
        let stage = Node('FeedbackStage', limit, source.token, [split.statement, update])
        suspension.stages := [EffectAppendStage(stage, split.request)]
        return self.emit_suspension(node, clause, kind, suspension)

    fn references_loop_index(self, nodes: list[Node], name: string) -> bool:
        for node in nodes:
            if node.value == name or self.references_loop_index(node.children, name):
                return true
        return false

    # Constructors evaluate explicit fields first, then missing defaults in
    # declaration order. A list must also finish each constructor before it
    # can start evaluating the next element. Make these boundaries explicit
    # so the normal binding stages own each completed value only once.
    fn expose_record_requests(self, statements: list[Node], operation: string, placeholders: list[string]) -> list[Node]:
        let commands: list[Node] = []
        for statement in statements:
            if statement.kind not in ['VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement'] or statement.children.len() == 0:
                commands.append(statement)
                continue
            let parts: list[Node] = [...statement.children]
            let value = parts.get(parts.len() - 1)
            let pending: list[Node] = []
            let replacement = self.suspended_constructor(value, operation, pending, placeholders)
            if (value.kind in ['RecordLiteral', 'ListLiteral'] and value.children.len() >= 2 and
                value.children.get(0).kind == 'SpreadExpression'):
                replacement := self.suspended_spread(value, operation, pending, placeholders)
            else if value.kind == 'MatchExpression':
                replacement := self.stage_match_subject(value, operation, pending, placeholders)
            else if value.kind == 'ListLiteral':
                replacement := self.suspended_collection(value, operation, pending, placeholders)
            else if value.kind == 'CallExpression' and value.value == 'reduce':
                replacement := self.singleton_reduce(value, operation, pending, placeholders)
            else if value.kind in ['CallExpression', 'BinaryExpression', 'TupleLiteral', 'StringTemplate']:
                replacement := self.suspended_operand_bindings(value, operation, pending, placeholders)
            if replacement is not Node or pending.len() == 0 or self.count_effect_requests(pending, operation) == 0:
                commands.append(statement)
                continue
            for binding in pending:
                commands.append(binding)
            parts.set(parts.len() - 1, replacement)
            commands.append(Node(statement.kind, statement.value, statement.token, parts))
        return commands

    fn suspended_collection(self, value: Node, operation: string, pending: list[Node], placeholders: list[string]) -> Option[Node]:
        let parts: list[Node] = []
        for member in value.children:
            let source = member
            if member.kind == 'CallExpression':
                if member.children.len() != 0:
                    return None
                let factory = self.suspension_routine(member, self.node_kind(member))
                if (factory is not Signature or factory.parameters.len() != 0 or factory.asynchronous or
                    factory.body.len() != 1 or factory.body.get(0).kind != 'ReturnStatement' or
                    factory.body.get(0).children.len() != 1):
                    return None
                source := factory.body.get(0).children.get(0)
                if source.kind != 'RecordLiteral' or self.node_kind(source) != factory.return_type:
                    return None
            if source.kind == 'RecordLiteral':
                let record_value = self.suspended_constructor(source, operation, pending, placeholders)
                if record_value is not Node:
                    return None
                let saved = self.stage_binding(record_value, self.node_kind(source), pending, placeholders)
                parts.append(saved)
            else if source.kind == 'ClassMemberAccess' and self.suspension_input_call(source):
                parts.append(source)
            else:
                return None
        return Node(value.kind, value.value, value.token, parts)

    fn suspended_constructor(self, node: Node, operation: string, pending: list[Node], placeholders: list[string]) -> Option[Node]:
        if node.kind != 'RecordLiteral':
            return None
        let kind = self.node_kind(node)
        let declaration = self.kinds.get(key(node.kind, node.token, node.value))
        let enumeration = self.layouts.enum_layout(kind)
        if declaration is Annotation and declaration.variant != '' and enumeration is EnumLayout:
            kind := enumeration.records.get(declaration.variant, '')
        let layout = self.layouts.record_layout(kind)
        if layout is not LoweredRecord or layout.scope != self.scope:
            return None
        let fields: list[Node] = []
        let supplied: set[string] = {}
        for field in node.children:
            if field.kind == 'TypeArguments':
                continue
            if field.kind != 'NamedArgument' or field.children.len() != 1:
                return None
            let argument = field.children.get(0)
            let value = self.stage_field(argument, operation, pending, placeholders)
            if value is None and self.stable_field_input(argument) and self.suspension_type(self.node_kind(argument)):
                # Receiver field reads precede missing defaults. Keep the
                # value itself, not a later read from a possibly changed object.
                let input = Node('EffectWriteInput', '', argument.token, [argument])
                value := self.stage_binding(input, self.node_kind(argument), pending, placeholders)
            if value is not Node:
                return None
            supplied.add(field.value)
            fields.append(Node(field.kind, field.value, field.token, [value]))
        for field in layout.fields:
            if supplied.contains(field.name):
                continue
            let initializer = layout.defaults.get(field.name)
            if initializer is not Node:
                return None
            if self.stage_literal(initializer, {}):
                continue
            let value = self.stage_field(initializer, operation, pending, placeholders)
            if value is None and initializer.kind == 'Identifier':
                let global_slot = self.global_slots.get(qualified(layout.scope, initializer.value))
                if global_slot is StorageSlot and self.suspension_type(global_slot.kind):
                    let input = Node('EffectDefaultSlot', initializer.value, initializer.token, [])
                    value := self.stage_binding(input, global_slot.kind, pending, placeholders)
            if value is not Node:
                return None
            fields.append(Node('NamedArgument', field.name, initializer.token, [value]))
        return Node(node.kind, node.value, node.token, fields)

    fn stage_field(self, value: Node, operation: string, pending: list[Node], placeholders: list[string]) -> Option[Node]:
        if self.stage_literal(value, {}):
            return value
        if value.kind == 'PerformExpression' and value.children.len() == 1:
            let reference = value.children.get(0)
            if self.effect_key(reference) != operation:
                return None
            let signature = match self.effect_operation(reference):
                Ok(target) => target.return_type
                Err(_) => ''
            if not self.suspension_type(signature):
                return None
            return self.stage_binding(value, signature, pending, placeholders)
        if value.kind != 'StringTemplate':
            return None
        let parts: list[Node] = []
        for part in value.children:
            let replacement = self.stage_field(part, operation, pending, placeholders)
            if replacement is not Node:
                return None
            parts.append(replacement)
        return Node(value.kind, value.value, value.token, parts)

    fn stage_binding(self, value: Node, kind: string, pending: list[Node], placeholders: list[string]) -> Node:
        let ordinal = placeholders.len()
        let name = `@suspended.field.{value.token.line}.{value.token.column}.{ordinal}`
        loop self.kinds.get(key('Identifier', value.token, name)) is Annotation:
            ordinal += 1
            name := `@suspended.field.{value.token.line}.{value.token.column}.{ordinal}`
        for tag in ['VariableDeclaration', 'Identifier']:
            let id = key(tag, value.token, name)
            placeholders.append(id)
            self.kinds.set(id, Annotation { kind: tag, token: value.token, value: name, inferred: kind })
        pending.append(Node('VariableDeclaration', name, value.token, [value]))
        return Node('Identifier', name, value.token, [])

    fn suspended_operand_bindings(self, value: Node, operation: string, pending: list[Node],
                                  placeholders: list[string]) -> Option[Node]:
        if value.children.len() < 2 or self.count_effect_requests([value], operation) < 2:
            return None
        if value.kind == 'CallExpression':
            let callee = self.signatures.get(qualified(self.scope, value.value))
            if (callee is not Signature or user_effects(callee) or callee.asynchronous or callee.generics.names.len() != 0 or
                callee.parameters.len() != value.children.len()):
                return None
        let parts: list[Node] = []
        for child in value.children:
            if value.kind == 'StringTemplate':
                if child.kind == 'TemplateText':
                    parts.append(child)
                    continue
                # Deferring conversion of a mutable object would change
                # what the template observes after the next operation.
                if child.kind != 'PerformExpression' or self.node_kind(child) != 'string':
                    return None
            let kind = self.node_kind(child)
            if (child.kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments'] or not self.suspension_type(kind) or
                self.count_effect_requests([child], operation) != 1):
                return None
            parts.append(self.stage_binding(child, kind, pending, placeholders))
        return Node(value.kind, value.value, value.token, parts)

    # Expanding declarations only inside the same module preserves the
    # identities of the operations referenced by nested field defaults.
    fn explicit_record_defaults(self, node: Node, active: set[string]) -> Node:
        if node.kind != 'RecordLiteral':
            return node
        let kind = self.node_kind(node)
        let declaration = self.kinds.get(key(node.kind, node.token, node.value))
        let enumeration = self.layouts.enum_layout(kind)
        if declaration is Annotation and declaration.variant != '' and enumeration is EnumLayout:
            kind := enumeration.records.get(declaration.variant, '')
        let layout = self.layouts.record_layout(kind)
        if layout is not LoweredRecord or layout.scope != self.scope or active.contains(kind):
            return node
        let nested = active.clone()
        nested.add(kind)
        let fields: list[Node] = []
        let supplied: set[string] = {}
        for field in node.children:
            if field.kind == 'TypeArguments':
                continue
            if field.kind != 'NamedArgument' or field.children.len() != 1:
                return node
            let value = self.explicit_record_defaults(field.children.get(0), nested)
            fields.append(Node(field.kind, field.value, field.token, [value]))
            supplied.add(field.value)
        for field in layout.fields:
            if supplied.contains(field.name):
                continue
            let initial = layout.defaults.get(field.name)
            if initial is not Node:
                return node
            let value = self.explicit_record_defaults(initial, nested)
            if value.kind not in ['RecordLiteral', 'PerformExpression'] and not self.stage_literal(value, {}):
                return node
            fields.append(Node('NamedArgument', field.name, initial.token, [value]))
        return Node(node.kind, node.value, node.token, fields)

    fn stable_field_input(self, expression: Node) -> bool:
        if expression.kind == 'ClassMemberAccess':
            return (expression.children.len() == 1 and expression.children.get(0).kind == 'ClassMemberAccess' and
                    expression.children.get(0).children.len() == 0)
        if expression.kind == 'BinaryExpression':
            return self.stable_field_input(expression.children.get(0)) and self.stable_field_input(expression.children.get(1))
        return expression.kind == 'Identifier' or self.stage_literal(expression, {})
