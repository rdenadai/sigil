    # The first straight-line suspension saves its inputs and local bindings
    # once. Continuations get their own local slots; the unused original
    # also runs its cleanup.
    fn handle_single_suspension(self, original: Node, clause: Node, kind: string) -> Result[Operand, CodegenError]:
        let projected = try self.local_try_projection(original, clause, kind)
        if projected is Operand:
            return Ok(projected)
        let placeholders: list[string] = []
        let result = self.lower_single_suspension(original, clause, kind, placeholders)
        for id in placeholders:
            let _ = self.kinds.remove(id)
        return result

    fn emit_split_clause(self, label: string, clause: Node, resumption: EffectResumption, outer: string,
                         operation: Signature, payload: string, environment: string = '',
                         define_only: bool = false, shared: list[string] = []) -> Result[Operand, CodegenError]:
        let staged = environment != ''
        let written: list[Node] = []
        let bindings = clause.children.get(clause.children.len() - 1).children
        for index in 0..(clause.children.len() - 2):
            written.append(clause.children.get(index))
        let own = self.clause_capture_names(clause)
        let names = shared.len() == 0 ? own : shared
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        if clause.value == '@feedback.dispatch':
            emitter.feedback_tail := written.get(written.len() - 1).children.get(0)
        emitter.returns := resumption.returned
        emitter.consuming_resumes := last_resumes(written)
        emitter.substitutions := self.substitutions
        emitter.effect_returns := true
        let shape = `[{names.len() + 2} x ptr]`
        if staged:
            emitter.staged_abort := emitter.effect_capture(shape, names.len() + 1)
        emitter.effect_handlers := staged ? emitter.effect_capture(shape, 0) : '%outside'
        emitter.effect_signal := '%signal'
        let callback_argument = staged ? '%resume_at' : resumption.callback
        emitter.effect_resumption := EffectResumption { ...resumption, callback: callback_argument, handlers: '%handlers',
            signal: '%signal', original_used: '%original_used', frame: '%frame' }
        emitter.bind_suspension_values('%arguments', self.effect_argument_type(operation), operation.parameter_types, bindings)
        let parameters = ['ptr %outside', 'ptr %handlers', 'ptr %signal', 'ptr %original_used', 'ptr %frame', 'ptr %arguments']
        if staged:
            parameters.set(0, 'ptr %environment')
            parameters.append('ptr %resume_at')
        let arguments = self.split_clause_arguments(resumption, staged ? environment : outer, payload, staged)
        for index in 0..names.len():
            let name = names.get(index)
            if name not in own:
                continue
            let slot = self.values.get(name)
            if slot is not StorageSlot:
                return Err(unsupported(clause))
            let address = `%captured{index}`
            if staged:
                address := emitter.effect_capture(shape, index + 1)
            else:
                parameters.append(`ptr {address}`)
                arguments.append(`ptr {slot.address}`)
            emitter.values.set(name, StorageSlot { ...slot, address: address })
        if not (try emitter.block(written, scoped=false)):
            return Err(unsupported(clause))
        let returned = self.layouts.llvm_type(resumption.returned)
        let callback = `@{label}.clause`
        let header = `internal {returned} {callback}({', '.join(parameters)})`
        self.native_declarations.set(callback, '\n'.join(emitter.defined_function(header, emitter.lines)))
        if define_only:
            return Ok(Operand { kind: resumption.returned, value: '' })
        let value = self.invoke_split(returned, callback, ', '.join(arguments))
        return Ok(Operand { kind: resumption.returned, value: value, owned: self.needs_storage(resumption.returned) })

    fn resume_effect_stage(self, node: Node) -> Result[Operand, CodegenError]:
        let resumption = self.effect_resumption
        if resumption is not EffectResumption:
            return Err(unsupported(node))
        let source = node.children.get(0)
        let argument = try self.convert(try self.expression(source), resumption.argument, source)
        if self.consuming_resumes.contains(`{node.token.line}:{node.token.column}`):
            self.lines.append(`    store i1 true, ptr {resumption.original_used}`)
        let returned = self.layouts.llvm_type(resumption.returned)
        let supplied = self.layouts.payload_type(resumption.argument)
        let effect_state = `ptr {resumption.handlers}, ptr {resumption.signal}, ptr {resumption.frame}`
        if resumption.callback == '%resume_at':
            effect_state := `{effect_state}, ptr %environment`
        let produced = self.invoke_split(returned, resumption.callback, `{supplied} {argument.value}, {effect_state}`)
        self.release(argument)
        try self.check_effect_abort()
        let value = Operand { kind: resumption.returned, value: produced, owned: self.needs_storage(resumption.returned) }
        if self.staged_abort != '':
            try self.unwind_staged_abort(value)
        return Ok(value)

    fn handle_direct_suspension(self, node: Node, clause: Node, kind: string) -> Result[Operand, CodegenError]:
        let subject = node.children.get(0)
        let request = subject
        let names: list[string] = []
        if subject.kind == 'StringTemplate':
            # Only the leading request is evaluated at entry. The suffix
            # reads enclosing locals *after* each resume, including writes
            # by the clause between independent runs of the continuation.
            if subject.children.len() == 0 or subject.children.get(0).kind != 'PerformExpression':
                return Err(unsupported(clause))
            request := subject.children.get(0)
            for index in 1..subject.children.len():
                let part = subject.children.get(index)
                if part.kind == 'TemplateText':
                    continue
                if part.kind != 'Identifier' or self.values.get(part.value) is not StorageSlot:
                    return Err(unsupported(clause))
                if part.value not in names:
                    names.append(part.value)
        let reference = request.children.get(request.children.len() - 1)
        let handled = clause.children.get(clause.children.len() - 2)
        if self.effect_key(reference) != self.effect_key(handled) or not self.suspension_type(kind):
            return Err(unsupported(clause))
        let operation = try self.effect_operation(reference)
        for index in 0..operation.parameter_types.len():
            if not self.suspension_input_call(request.children.get(index)):
                return Err(unsupported(clause))
        let returned = Node('ReturnStatement', '', request.token, [subject])
        let computation = Signature('', request.token, [], [], kind, [returned], GenericParameters())
        let suspension = EffectSuspension(computation, operation, request, [], [], [], 0, [returned], [], None)
        suspension.live_captures := names
        return self.emit_suspension(node, clause, kind, suspension)

    # A receiver and its fallback are mutually exclusive, even when both
    # handlers are multi-shot. Dispatch one clause from the saved option,
    # sharing the immutable continuation but never the two clause bodies.
    fn dispatch_split_clause(self, label: string, clause: Node, resumption: EffectResumption, outer: string,
                             suspension: EffectSuspension, payload: string, environment: string) -> Result[Operand, CodegenError]:
        let request = suspension.request
        if request.kind != 'EffectOptionalPair':
            return self.emit_split_clause(label, clause, resumption, outer, suspension.operation, payload,
                                          environment=environment, shared=suspension.stage_captures)
        let index = suspension.computation.parameter_index(request.value)
        let id = self.next_label()
        let shape = self.effect_storage_type(suspension.frame_kinds)
        let field = self.output(`getelementptr inbounds {shape}, ptr {resumption.frame}, i32 0, i32 {index}`)
        let tag = self.output(`load i8, ptr {field}`)
        let present = self.output(`icmp ne i8 {tag}, 0`)
        let ty = self.layouts.payload_type(resumption.returned)
        let slot = self.entry_slot(ty)
        self.lines.append(`    br i1 {present}, label %effect_some{id}, label %effect_none{id}`)
        self.lines.append(`effect_some{id}:`)
        let left = try self.emit_split_clause(label, clause, resumption, outer, suspension.operation, payload)
        self.lines.append(`    store {ty} {left.value}, ptr {slot}`)
        self.lines.append(`    br label %effect_chosen{id}`)
        self.lines.append(`effect_none{id}:`)
        let alternate = suspension.stage_clauses.get(1)
        let contract = try self.effect_operation(alternate.children.get(alternate.children.len() - 2))
        let right = try self.emit_split_clause(`{label}.fallback`, alternate, resumption, outer, contract, payload)
        self.lines.append(`    store {ty} {right.value}, ptr {slot}`)
        self.lines.append(`    br label %effect_chosen{id}`)
        self.lines.append(`effect_chosen{id}:`)
        let selected = self.output(`load {ty}, ptr {slot}`)
        return Ok(Operand { ...left, value: selected })

    # A discarded, conditional resume can still hold the original delegated
    # request. Specialize an outer clause that copies a single constant
    # answer and returns it unchanged. Save the guard before any cleanup
    # mutates its inputs. A skipped copy creates no additional original.
    fn guarded_copy(self, commands: list[Node], routine: Signature, active: Node, placeholders: list[string]) -> list[Node]:
        let supplied = self.delegated_answer([active.children.get(0), active.children.get(1)])
        if (supplied is not Node or supplied.kind != 'IntegerLiteral' or active.children.get(3).children.len() != 0 or
            active.children.get(0).kind != 'VariableDeclaration' or self.node_kind(supplied) != routine.return_type):
            return []
        let binding = commands.get(0)
        if binding.children.len() == 0 or self.node_kind(binding) != routine.return_type:
            return []
        let expression = binding.children.get(binding.children.len() - 1)
        if expression.kind != 'HandleExpression' or expression.children.len() != 2:
            return []
        let call = expression.children.get(0)
        let clause = expression.children.get(1)
        if (call.kind != 'CallExpression' or call.children.len() != 1 or call.children.get(0).kind != 'Identifier' or
            routine.parameter_index(call.children.get(0).value) != 0 or clause.children.len() != 4 or
            clause.children.get(3).children.len() != 0 or not routine.parameter_types.get(0).starts_with('list[')):
            return []
        let source = self.signatures.get(qualified(self.scope, call.value))
        if (source is not Signature or source.module_name != self.scope or source.asynchronous or source.generics.names.len() != 0 or
            source.measure_group != '' or source.body.len() != 1 or source.return_type != routine.return_type or
            source.parameter_types != routine.parameter_types or source.parameter_index(call.children.get(0).value) != 0):
            return []
        let protected = source.body.get(0)
        if (protected.kind != 'TryStatement' or protected.children.len() != 2 or protected.children.get(1).kind != 'FinallyClause' or
            protected.children.get(0).children.len() != 2):
            return []
        let cleanup = protected.children.get(1)
        for command in cleanup.children:
            if (not self.prefix_list_append(command, routine, []) or
                not self.stage_literal(command.children.get(0).children.get(0), {})):
                return []
        let first = protected.children.get(0).children.get(0)
        let returned = protected.children.get(0).children.get(1)
        if (first.kind != 'VariableDeclaration' or first.children.len() == 0 or returned.kind != 'ReturnStatement' or
            returned.children.len() != 1):
            return []
        let initial = first.children.get(first.children.len() - 1)
        let sum = returned.children.get(0)
        if (initial.kind != 'PerformExpression' or initial.children.len() != 1 or self.effect_key(initial.children.get(0)) != self.effect_key(clause.children.get(2)) or
            sum.kind != 'BinaryExpression' or sum.value != '+' or sum.children.get(0).kind != 'Identifier' or
            sum.children.get(0).value != first.value or self.node_kind(sum) != routine.return_type):
            return []
        let next = sum.children.get(1)
        if (next.kind != 'PerformExpression' or next.children.len() != 1 or
            self.effect_key(next.children.get(0)) != self.effect_key(active.children.get(2))):
            return []
        let condition = clause.children.get(0)
        let final = self.delegated_answer([clause.children.get(1)])
        if (condition.kind != 'ConditionalStatement' or condition.children.len() != 1 or final is not Node or
            final.kind != 'IntegerLiteral' or self.node_kind(final) != routine.return_type):
            return []
        let branch = condition.children.get(0)
        let guard = branch.children.get(0)
        let body = branch.children.get(1)
        if body.children.len() != 1 or not self.suspension_prefix_expression(guard):
            return []
        let discarded = body.children.get(0)
        if discarded.kind != 'VariableDeclaration' or discarded.value != '_' or discarded.children.len() == 0:
            return []
        let copy = discarded.children.get(discarded.children.len() - 1)
        if (copy.kind != 'ResumeExpression' or copy.children.len() != 1 or copy.children.get(0).kind != 'IntegerLiteral' or
            self.node_kind(copy.children.get(0)) != routine.return_type):
            return []
        let steps: list[Node] = []
        let enabled = self.stage_binding(guard, 'bool', steps, placeholders)
        let value = Node(sum.kind, sum.value, sum.token, [copy.children.get(0), supplied])
        let ignored = Node(discarded.kind, discarded.value, discarded.token, [value])
        let copied = Node(body.kind, '', body.token, [ignored, ...cleanup.children])
        let execute = Node(branch.kind, branch.value, branch.token, [enabled, copied])
        steps.append(Node(condition.kind, '@effect.copy', condition.token, [execute]))
        let held = Node(body.kind, '', body.token, [...cleanup.children, ...cleanup.children])
        let extra = Node(branch.kind, branch.value, branch.token, [enabled, held])
        let pending = Node(cleanup.kind, '', cleanup.token, [...cleanup.children, Node(condition.kind, '', condition.token, [extra])])
        let resumed = Node(sum.kind, sum.value, sum.token, [final, next])
        let fields: list[Node] = [...binding.children]
        fields.set(fields.len() - 1, resumed)
        let result = Node(binding.kind, binding.value, binding.token, fields)
        let block = Node('Block', '', protected.token, [result])
        let completed = Node(cleanup.kind, '', cleanup.token, held.children)
        let suffix: list[Node] = []
        for index in 1..commands.len():
            suffix.append(commands.get(index))
        let tail = Node('Block', '', protected.token, suffix)
        steps.append(Node('EffectBoundTry', '', protected.token, [block, pending, tail, completed]))
        return steps

    # Eager operands dispatch inside-out. Choose the first request owned
    # by this handler, leaving ambient requests in their original scope.
    # A later operand is evaluated separately after every resume.
    fn eager_operand_request(self, handler: Node) -> Option[Node]:
        let subject = handler.children.get(0)
        let requests: list[Node] = []
        if not self.collect_eager_requests(subject, requests) or requests.len() == 0:
            return None
        if requests.len() == 1 and requests.get(0) is subject:
            return None
        for request in requests:
            let operation = self.effect_key(request.children.get(request.children.len() - 1))
            for index in 1..handler.children.len():
                let clause = handler.children.get(index)
                if self.effect_key(clause.children.get(clause.children.len() - 2)) == operation:
                    return request
        return None

    fn collect_eager_requests(self, node: Node, requests: list[Node]) -> bool:
        if node.kind == 'EffectOperandFinally':
            return self.collect_eager_requests(node.children.get(0), requests)
        if node.kind == 'BinaryExpression' and signed(self.node_kind(node)):
            return self.collect_eager_requests(node.children.get(0), requests) and self.collect_eager_requests(node.children.get(1), requests)
        if node.kind == 'CallExpression' and node.value == 'print' and node.children.len() == 1:
            return self.collect_eager_requests(node.children.get(0), requests)
        if node.kind == 'EffectOperandScope':
            let binding = node.children.get(0)
            return self.collect_eager_requests(binding.children.get(0), requests) and self.collect_eager_requests(node.children.get(1), requests)
        if node.kind == 'CallExpression':
            let reference = self.kinds.get(key(node.kind, node.token, node.value))
            if reference is Annotation and reference.reference_module == '@new':
                if not self.suspension_constructor_input(node):
                    return false
            else:
                let target = self.signatures.get(qualified(self.scope, node.value))
                if (target is not Signature or target.asynchronous or target.parameters.len() != node.children.len() or
                    target.generics.names.len() != 0 or user_effects(target)):
                    return self.suspension_input_call(node)
            for part in node.children:
                if part.kind in ['SpreadExpression', 'NamedArgument'] or not self.collect_eager_requests(part, requests):
                    return false
            return true
        if node.kind == 'PerformExpression':
            if not self.suspension_type(self.node_kind(node)):
                return false
            for index in 0..(node.children.len() - 1):
                if not self.collect_eager_requests(node.children.get(index), requests):
                    return false
            requests.append(node)
            return true
        if node.kind == 'StringTemplate':
            for part in node.children:
                if part.kind != 'TemplateText' and (self.node_kind(part) != 'string' and not self.suspension_value(self.node_kind(part))):
                    return false
                if not self.collect_eager_requests(part, requests):
                    return false
            return true
        if node.kind == 'Parenthesized' and node.children.len() == 1:
            return self.collect_eager_requests(node.children.get(0), requests)
        return self.suspension_input_call(node)

    fn contains_operand(self, subject: Node, request: Node) -> bool:
        if subject is request:
            return true
        for part in subject.children:
            if self.contains_operand(part, request):
                return true
        return false

    fn snapshot_eager_operands(self, expression: Node, request: Node, reply: Node,
                               prefix: list[Node], placeholders: list[string]) -> Option[Node]:
        if expression is request:
            return reply
        if expression.kind == 'EffectOperandScope':
            let binding = expression.children.get(0)
            let body = expression.children.get(1)
            if self.contains_operand(binding, request):
                let value = self.snapshot_eager_operands(binding.children.get(0), request, reply, prefix, placeholders)
                if value is not Node:
                    return None
                let step = Node(binding.kind, binding.value, binding.token, [value])
                return Node(expression.kind, expression.value, expression.token, [step, body])
            prefix.append(binding)
            return self.snapshot_eager_operands(body, request, reply, prefix, placeholders)
        let parts: list[Node] = [...expression.children]
        for index in 0..parts.len():
            let part = parts.get(index)
            if self.contains_operand(part, request):
                let nested = self.snapshot_eager_operands(part, request, reply, prefix, placeholders)
                if nested is not Node:
                    return None
                parts.set(index, nested)
                return Node(expression.kind, expression.value, expression.token, parts)
            if self.stage_literal(part, {}):
                continue
            let kind = self.node_kind(part)
            if not self.suspension_type(kind):
                return None
            parts.set(index, self.stage_binding(part, kind, prefix, placeholders))
        return None

    fn handle_operand_request(self, handler: Node, request: Node, kind: string) -> Result[Operand, CodegenError]:
        let previous = self.values
        self.values := previous.clone()
        let start = self.managed_slots.len()
        let placeholders: list[string] = []
        let result = self.emit_operand_request(handler, request, kind, placeholders)
        self.release_temporaries(start)
        self.values := previous
        for site in placeholders:
            let _ = self.kinds.remove(site)
        return result

    fn emit_operand_request(self, handler: Node, request: Node, kind: string,
                            placeholders: list[string]) -> Result[Operand, CodegenError]:
        let reference = request.children.get(request.children.len() - 1)
        let identity = self.effect_key(reference)
        let operation = try self.effect_operation(reference)
        let prefix: list[Node] = []
        let body: list[Node] = []
        let reply = self.stage_binding(request, operation.return_type, body, placeholders)
        let remaining = self.snapshot_eager_operands(handler.children.get(0), request, reply, prefix, placeholders)
        if remaining is not Node or try self.block(prefix, scoped=false):
            return Err(unsupported(request))
        let active: Option[Node] = None
        let parts = [remaining]
        let names: set[string] = {}
        self.collect_lambda_captures(remaining, {reply.value}, names)
        for index in 1..handler.children.len():
            let clause = handler.children.get(index)
            let id = self.effect_key(clause.children.get(clause.children.len() - 2))
            if id == identity:
                active := clause
            if self.count_effect_requests([remaining], id) > 0:
                parts.append(clause)
                for name in self.clause_capture_names(clause):
                    names.add(name)
        if active is not Node:
            return Err(unsupported(request))
        let clause = active
        let bindings = clause.children.get(clause.children.len() - 1)
        if bindings.value == 'short' and clause.children.get(0).kind == 'ResumeExpression':
            let action = clause.children.get(0)
            let tail = Node('ReturnStatement', 'RETURN', action.token, [action])
            let ordinary = Node(bindings.kind, '', bindings.token, bindings.children)
            clause := Node(clause.kind, clause.value, clause.token, [tail, reference, ordinary])
        let value = parts.len() > 1 ? Node(handler.kind, handler.value, handler.token, parts) : remaining
        body.append(Node('ReturnStatement', 'RETURN', request.token, [value]))
        let computation = Signature('', request.token, [], [], kind, body, GenericParameters())
        let cleanup = self.operand_cleanup(handler.children.get(0), request)
        let frame = EffectSuspension(computation, operation, request, cleanup, [], [], 0, body, [], None)
        for name in names:
            frame.live_captures.append(name)
        frame.live_captures.sort()
        let depth = self.count_effect_requests([remaining], identity)
        let site = Node(request.kind, `@operand.{request.token.line}.{request.token.column}.{depth}`, request.token, request.children)
        let current = Node(handler.kind, handler.value, handler.token, [site, clause])
        return self.emit_suspension(current, clause, kind, frame)

    fn eager_operand_handler(self, original: Node, kind: string) -> Result[Option[Operand], CodegenError]:
        let placeholders: list[string] = []
        let parts: list[Node] = [...original.children]
        let subject = self.expand_template_call(parts.get(0), placeholders)
        if subject.kind == 'CallExpression':
            let method = self.definite_method_operand(original, placeholders)
            if method is Node:
                subject := method
        parts.set(0, self.expand_operand_methods(subject, placeholders))
        let handler = Node(original.kind, original.value, original.token, parts)
        let selected = self.eager_operand_request(handler)
        let answer: Option[Operand] = None
        if selected is Node:
            answer := try self.handle_operand_request(handler, selected, kind)
        for site in placeholders:
            let _ = self.kinds.remove(site)
        return Ok(answer)

    # A monomorphic string-producing method can expose its requests.
    # Bind the receiver and the explicit or default argument in separate
    # scopes. Each may suspend, and each must run once before its uses.
    fn expand_operand_methods(self, node: Node, placeholders: list[string]) -> Node:
        if node.kind in ['PerformExpression', 'StringTemplate', 'Parenthesized', 'CallExpression']:
            let parts: list[Node] = []
            for part in node.children:
                parts.append(self.expand_operand_methods(part, placeholders))
            return Node(node.kind, node.value, node.token, parts)
        if node.kind not in ['ClassMemberAccess', 'ReceiverMember'] or node.children.len() == 0 or self.node_kind(node) != 'string':
            return node
        let call = node.children.get(node.children.len() - 1)
        if call.kind != 'CallExpression' or call.children.len() > 1:
            return node
        let receiver = node.children.get(0)
        if node.kind == 'ClassMemberAccess':
            let slot = self.values.get(node.value)
            if slot is not StorageSlot:
                return node
            receiver := self.staged_member(Node('Identifier', node.value, node.token, []), slot.kind, placeholders)
        let concrete = self.node_kind(receiver)
        let layout = self.layouts.object_layout(concrete)
        if layout is not LoweredClass or layout.bindings.len() != 0:
            return node
        let method = layout.method(call.value)
        let owner = layout.methods.get(call.value)
        if (method is not ClassMethod or owner is not ClassLayout or owner.module_name != self.scope or
            method.is_static or method.signature.asynchronous):
            return node
        let routine = method.signature
        if (routine.parameter_types != ['string'] or routine.return_type != 'string' or routine.body.len() != 1 or
            routine.generics.names.len() != 0 or routine.measure_group != '' or self.has_precondition(routine)):
            return node
        for unit in self.layouts.modules.values():
            let records = unit.analysis.records
            for name, parents in records.class_ancestors:
                if parents.contains(owner.name):
                    let child = records.class_layouts.get(name)
                    if child is ClassLayout and child.methods.contains(call.value):
                        return node
        let returned = routine.body.get(0)
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1 or returned.children.get(0).kind != 'StringTemplate':
            return node
        let parameter = routine.parameters.get(0)
        if call.children.len() == 0 and parameter.children.len() != 2:
            return node
        let argument = call.children.len() == 1 ? call.children.get(0) : parameter.children.get(1)
        if (self.node_kind(argument) != 'string' or argument.kind == 'NamedArgument' or
            call.children.len() == 0 and self.references_loop_index([argument], 'self')):
            return node
        let slots: list[Node] = []
        let first = self.stage_binding(receiver, concrete, slots, placeholders)
        let second = self.stage_binding(argument, 'string', slots, placeholders)
        let mapped = self.project_operand(returned.children.get(0), first, second, parameter.value, placeholders)
        if mapped is not Node:
            return node
        let body = self.staged_member(Node('EffectOperandScope', second.value, node.token, [slots.get(1), mapped]), 'string', placeholders)
        return self.staged_member(Node('EffectOperandScope', first.value, node.token, [slots.get(0), body]), 'string', placeholders)

    fn project_operand(self, node: Node, receiver: Node, argument: Node, parameter: string,
                       placeholders: list[string]) -> Option[Node]:
        if node.kind == 'Identifier' and node.value == parameter:
            return argument
        if node.kind == 'ClassMemberAccess' and node.value == 'self' and node.children.len() == 1:
            let field = node.children.get(0)
            if field.kind == 'ClassMemberAccess' and field.children.len() == 0 and self.node_kind(node) == 'string':
                return self.staged_member(Node(node.kind, receiver.value, node.token, [field]), 'string', placeholders)
        if node.kind in ['TemplateText', 'StringLiteral', 'OperationReference']:
            return node
        if node.kind not in ['StringTemplate', 'PerformExpression']:
            return None
        let parts: list[Node] = []
        for part in node.children:
            let mapped = self.project_operand(part, receiver, argument, parameter, placeholders)
            if mapped is not Node:
                return None
            parts.append(mapped)
        return Node(node.kind, node.value, node.token, parts)

    fn operand_scope(self, node: Node) -> Result[Operand, CodegenError]:
        if node.kind == 'EffectOperandFinally':
            let result = try self.expression(node.children.get(0))
            let retained = self.retain(result)
            if try self.block(node.children.get(1).children):
                return Err(unsupported(node))
            return Ok(Operand { ...result, value: retained, owned: self.needs_storage(result.kind) })
        let previous = self.values
        self.values := previous.clone()
        let start = self.managed_slots.len()
        if try self.statement(node.children.get(0)):
            return Err(unsupported(node))
        let value = try self.expression(node.children.get(1))
        let held = self.retain(value)
        self.release_temporaries(start)
        self.values := previous
        return Ok(Operand { ...value, value: held, owned: self.needs_storage(value.kind) })

    fn split_clause_arguments(self, resumption: EffectResumption, outer: string, payload: string, staged: bool) -> list[string]:
        let arguments = [`ptr {outer}`, `ptr {resumption.handlers}`, `ptr {resumption.signal}`, `ptr {resumption.original_used}`,
                         `ptr {resumption.frame}`, `ptr {payload}`]
        if staged:
            arguments.append(`ptr {resumption.callback}`)
        return arguments
