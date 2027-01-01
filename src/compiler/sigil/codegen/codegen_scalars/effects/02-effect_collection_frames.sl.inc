    fn fold_sequence_element(self, collection: string) -> string:
        let element = variadic_tuple_element(collection)
        return element != '' ? element : list_element(collection)

    fn fold_source_kind(self, source: Node, routine: Signature) -> string:
        # A for loop may annotate its sequence with the backing list
        # type. The call frame still uses the declared variadic tuple.
        let position = routine.parameter_index(source.value)
        if source.kind == 'Identifier' and position >= 0:
            let declared = routine.parameter_types.get(position)
            if variadic_tuple_element(declared) != '':
                return declared
        return self.node_kind(source)

    # A variadic tuple uses frozen list storage. Keep the formatted
    # operation argument alive until the clause releases its last copy.
    fn fold_input_allowed(self, operation: Signature, iteration: Node, routine: Signature) -> bool:
        if operation.parameter_types.len() == 0:
            return true
        let bindings = iteration.children.get(0).children
        let source = iteration.children.get(1)
        let body = iteration.children.get(2).children
        if (operation.parameter_types != ['string'] or variadic_tuple_element(self.fold_source_kind(source, routine)) == '' or
            bindings.len() != 1 or body.len() == 0 or body.get(0).kind != 'VariableDeclaration' or body.get(0).children.len() == 0):
            return false
        let parts = body.get(0).children
        let request = parts.get(parts.len() - 1)
        if request.kind != 'PerformExpression' or request.children.len() != 2:
            return false
        let value = request.children.get(0)
        if self.node_kind(value) != 'string':
            return false
        return self.stage_literal(value, {bindings.get(0).value})

    # Consecutive collections share their objects, but each resumption
    # owns a separate position, item and accumulator. Enter the next loop
    # only after exhausting the current source in this branch.
    fn paired_collection_request(self, iteration: Node, routine: Signature, position: int64, operation: string,
                                 accumulator: string) -> Option[Node]:
        if iteration.kind != 'ForStatement' or iteration.children.len() != 3:
            return None
        let bindings = iteration.children.get(0).children
        let source = iteration.children.get(1)
        let body = iteration.children.get(2).children
        let kind = routine.parameter_types.get(position)
        if (source.kind != 'Identifier' or routine.parameter_index(source.value) != position or
            bindings.len() != 1 or bindings.get(0).kind != 'IdentifierPattern' or bindings.get(0).value == accumulator or
            body.len() == 0 or self.count_effect_requests(body, operation) != 1 or
            list_element(kind) == '' and array_parts(kind).len() != 2 or not signed(self.fold_element(kind))):
            return None
        let first = body.get(0)
        if first.kind not in ['VariableDeclaration', 'AssignmentExpression'] or first.children.len() == 0:
            return None
        let request = first.children.get(first.children.len() - 1)
        if request.kind != 'PerformExpression' or request.children.len() != 2 or self.effect_key(request.children.get(1)) != operation:
            return None
        let input = request.children.get(0)
        if input.kind == 'CastExpression' and input.children.len() == 1:
            input := input.children.get(0)
        if input.kind != 'Identifier' or input.value != bindings.get(0).value:
            return None
        for step in body:
            if step.kind == 'AssignmentExpression':
                if step.children.get(0).kind != 'Identifier' or step.children.get(0).value != accumulator:
                    return None
            else if step.kind == 'ClassMemberAccess':
                if (routine.parameter_index(step.value) < 0 or step.children.len() != 1 or
                    step.children.get(0).kind != 'CallExpression' or step.children.get(0).value != 'set'):
                    return None
            else if step is not first:
                return None
        return request

    fn paired_collection_folds(self, node: Node, clause: Node, routine: Signature, commands: list[Node],
                               operation: string) -> Result[Option[Operand], CodegenError]:
        if (commands.len() != 4 or routine.parameters.len() != 2 or routine.return_type != 'int32' or
            routine.measure_group != '' or routine.asynchronous or node.children.get(0).children.len() != 2):
            return Ok(None)
        let initial = commands.get(0)
        let returned = commands.get(3)
        if (initial.kind != 'VariableDeclaration' or self.node_kind(initial) != 'int32' or initial.children.len() == 0 or
            initial.children.get(initial.children.len() - 1).kind != 'IntegerLiteral' or returned.kind != 'ReturnStatement' or
            returned.children.len() != 1 or returned.children.get(0).kind != 'Identifier' or returned.children.get(0).value != initial.value):
            return Ok(None)
        let first = self.paired_collection_request(commands.get(1), routine, 0, operation, initial.value)
        let second = self.paired_collection_request(commands.get(2), routine, 1, operation, initial.value)
        if first is not Node or second is not Node:
            return Ok(None)
        let contract = try self.effect_operation(clause.children.get(clause.children.len() - 2))
        if contract.parameter_types != ['int32'] or contract.return_type != 'int32':
            return Ok(None)
        let subject = node.children.get(0)
        let start = self.managed_slots.len()
        let arguments = try self.call_arguments(subject, routine, self.scope, symbol(self.scope, routine.name))
        let seed = initial.children.get(initial.children.len() - 1)
        let value = try self.convert(try self.expression(seed), 'int32', seed)
        let key_value = encoding.hex(encoding.utf8(`{self.scope}:{routine.name}`))
        let label = `.sigil.effect.sequence.{key_value}.{node.token.line}.{node.token.column}.{self.next_label()}`
        let previous = self.effect_signal
        if previous == 'null':
            self.effect_signal := self.entry_slot('ptr')
            self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        let context = try self.clause_environment(clause, self.effect_handlers)
        try self.collection_phase(`{label}.second`, '', clause, routine, contract, initial, commands.get(2), second, 1)
        try self.collection_phase(`{label}.first`, `{label}.second`, clause, routine, contract, initial, commands.get(1), first, 0)
        let state = `ptr {arguments.get(0).value}, ptr {arguments.get(1).value}, i64 0, i32 {value.value}`
        let extra = `ptr {self.effect_handlers}, ptr {self.effect_signal}, ptr {context}`
        let result = self.output(`call i32 @{label}.first.walk({state}, {extra})`)
        try self.check_effect_abort()
        self.release_temporaries(start)
        self.effect_signal := previous
        return Ok(Operand { kind: 'int32', value: result })

    fn collection_phase(self, label: string, following: string, clause: Node, routine: Signature, contract: Signature,
                        initial: Node, iteration: Node, request: Node, index: int64) -> Result[None, CodegenError]:
        let stage = EffectResumption { callback: `@{label}.resume`, returned: 'int32', argument: 'int32',
            handlers: '%handlers', signal: '%signal', frame: '%frame', original_used: '%used' }
        let _ = try self.emit_split_clause(label, clause, stage, self.effect_handlers, contract, 'null',
                                           environment='%environment', define_only=true)
        let kind = routine.parameter_types.get(index)
        let element = self.fold_element(kind)
        let variables = iteration.children.get(0).children
        let kinds = [...routine.parameter_types, 'int64', element, 'int32']
        let shape = self.effect_storage_type(kinds)
        let walker = self.suspension_emitter(None)
        walker.returns := 'int32'
        let source = index == 0 ? '%left' : '%right'
        let fixed = array_parts(kind)
        let length = fixed.len() == 2 ? fixed.get(1) : walker.list_length(source)
        let more = walker.output(`icmp ult i64 %index, {length}`)
        walker.lines.append(`    br i1 {more}, label %step, label %done`)
        walker.lines.append('done:')
        let final_value = '%total'
        if following != '':
            let call = 'ptr %left, ptr %right, i64 0, i32 %total, ptr %handlers, ptr %signal, ptr %environment'
            final_value := walker.output(`call i32 @{following}.walk({call})`)
        walker.lines.append(`    ret i32 {final_value}`)
        walker.lines.append('step:')
        let item = Operand { kind: element, value: '' }
        if fixed.len() == 2:
            item := walker.read_array_element(Operand { kind: kind, value: source }, '%index', element)
        else:
            let storage = walker.entry_slot(self.layouts.element_storage_type(element))
            let access = list_access_name(element, 'get')
            let _ = walker.output(`call i8 @{access}(ptr {source}, i64 %index, ptr {storage})`)
            item := Operand { kind: element, value: walker.load_element(storage, element) }
        walker.bind(variables.get(0).value, item)
        let input = request.children.get(0)
        let answer = try walker.convert(try walker.expression(input), 'int32', input)
        let payload = walker.entry_slot('i32')
        walker.lines.append(`    store i32 {answer.value}, ptr {payload}`)
        let frame = walker.entry_slot(shape)
        walker.save_suspension_value(frame, shape, 0, Operand { kind: kinds.get(0), value: '%left' })
        walker.save_suspension_value(frame, shape, 1, Operand { kind: kinds.get(1), value: '%right' })
        walker.save_suspension_value(frame, shape, 2, Operand { kind: 'int64', value: '%index' })
        walker.save_suspension_value(frame, shape, 3, item)
        walker.save_suspension_value(frame, shape, 4, Operand { kind: 'int32', value: '%total' })
        let used = walker.entry_slot('i1')
        walker.lines.append(`    store i1 false, ptr {used}`)
        let actual = EffectResumption { ...stage, frame: frame, original_used: used }
        let args = walker.split_clause_arguments(actual, '%environment', payload, true)
        let result = walker.output(`call i32 @{label}.clause({', '.join(args)})`)
        walker.lines.append(`    ret i32 {result}`)
        let parameters = 'ptr %left, ptr %right, i64 %index, i32 %total, ptr %handlers, ptr %signal, ptr %environment'
        let header = `internal i32 @{label}.walk({parameters})`
        self.native_declarations.set(`@{label}.walk`, '\n'.join(walker.defined_function(header, walker.lines)))
        let next = self.suspension_emitter(None)
        next.returns := 'int32'
        next.effect_returns := true
        next.effect_handlers := '%handlers'
        next.effect_signal := '%signal'
        next.replaced_perform := request.token
        next.performed_value := 'int32'
        next.bind_suspension_values('%frame', shape, kinds, routine.parameters)
        next.bind_suspension_values('%frame', shape, kinds, variables, offset=3)
        next.bind_suspension_values('%frame', shape, kinds, [initial], offset=4)
        if try next.block(iteration.children.get(2).children):
            return Err(unsupported(iteration))
        let sources: list[string] = []
        for position in 0..2:
            let address = next.output(`getelementptr inbounds {shape}, ptr %frame, i32 0, i32 {position}`)
            sources.append(next.output(`load ptr, ptr {address}`))
        let place = next.output(`getelementptr inbounds {shape}, ptr %frame, i32 0, i32 2`)
        let cursor = next.output(`load i64, ptr {place}`)
        let advanced = next.output(`add i64 {cursor}, 1`)
        let slot = next.values.get(initial.value)
        if slot is not StorageSlot:
            return Err(unsupported(initial))
        let total = next.load_slot(slot, 'int32')
        let state = `ptr {sources.get(0)}, ptr {sources.get(1)}, i64 {advanced}, i32 {total.value}`
        let after = next.output(`call i32 @{label}.walk({state}, ptr %handlers, ptr %signal, ptr %environment)`)
        try next.check_effect_abort()
        try next.emit_return_value(Operand { kind: 'int32', value: after })
        let resume_args = 'i32 %answer, ptr %handlers, ptr %signal, ptr %frame, ptr %environment'
        let resume_header = `internal i32 {stage.callback}({resume_args})`
        self.native_declarations.set(stage.callback, '\n'.join(next.defined_function(resume_header, next.lines)))
        return Ok(None)

    # Stage only strict operands. In f(left(), perform ask(), right()), the
    # frame owns left() before dispatch and right() runs once per resume.
    # Short-circuit operators need their own branches and must stay lazy.
    fn text_operand(self, node: Node, operation: string, answer: string, pending: list[Node],
                    placeholders: list[string]) -> Option[Node]:
        if self.suspension_input_call(node):
            return node
        let performing = node.kind == 'PerformExpression'
        let limit = node.children.len()
        if performing:
            if limit == 0 or self.effect_key(node.children.get(limit - 1)) != operation:
                return None
            limit -= 1
        else if node.kind == 'LogicalExpression':
            if node.token.value not in ['==', '!=', '<', '<=', '>', '>=']:
                return None
        else if node.kind not in ['BinaryExpression', 'Parenthesized', 'UnaryExpression', 'CastExpression',
                                  'CallExpression', 'ArrayLiteral', 'ListLiteral', 'TupleLiteral', 'IndexExpression']:
            return None
        let last: int64 = -1
        for index in 0..limit:
            let child = node.children.get(index)
            if child.kind in ['SpreadExpression', 'NamedArgument', 'TypeArguments']:
                return None
            if self.count_effect_requests([child], operation) > 0:
                last := index
        if not performing and last < 0:
            return None
        let parts: list[Node] = [...node.children]
        for index in 0..limit:
            let child = node.children.get(index)
            if index > last:
                if not self.suspension_input_call(child):
                    return None
                continue
            let value = self.text_operand(child, operation, answer, pending, placeholders)
            if value is not Node:
                return None
            # Constants need no slots. Preserve their source form so a
            # context-dependent numeric literal keeps its original width.
            if index < last and child.kind not in ['PerformExpression', 'IntegerLiteral', 'FloatLiteral', 'CharLiteral',
                                                   'BooleanLiteral', 'StringLiteral', 'NoneLiteral']:
                let kind = self.node_kind(value)
                if not self.suspension_type(kind):
                    return None
                parts.set(index, self.stage_binding(value, kind, pending, placeholders))
            else:
                parts.set(index, value)
        let rebuilt = Node(node.kind, node.value, node.token, parts)
        if performing:
            return self.stage_binding(rebuilt, answer, pending, placeholders)
        return self.suspension_input_call(rebuilt) ? rebuilt : None

    fn text_operand_steps(self, steps: list[Node], operation: string, answer: string,
                          placeholders: list[string]) -> list[Node]:
        let pending: list[Node] = []
        for step in steps:
            if (step.kind not in ['AssignmentExpression', 'VariableDeclaration', 'CallExpression'] or
                step.children.len() == 0 or self.suspension_input_call(step)):
                pending.append(step)
                continue
            let last = step.children.len() - 1
            let source = step.kind == 'CallExpression' ? step : step.children.get(last)
            if source.kind == 'PerformExpression' and self.count_effect_requests(source.children, operation) == 0:
                pending.append(step)
                continue
            let value = self.text_operand(source, operation, answer, pending, placeholders)
            if value is not Node:
                return []
            if step.kind == 'CallExpression':
                pending.append(value)
            else:
                let parts: list[Node] = [...step.children]
                parts.set(last, value)
                pending.append(Node(step.kind, step.value, step.token, parts))
        return pending

    # A loop can reassign its text variable before performing an operation.
    # The iteration still reads the original source. Each continuation must
    # carry the variable's new value independently of that source and cursor.
    fn text_accumulator(self, node: Node, clause: Node, routine: Signature, reference: Node,
                         placeholders: list[string]) -> Result[Option[Operand], CodegenError]:
        let commands = routine.body
        let kind = routine.return_type
        if (routine.parameter_types != ['string'] or not self.suspension_value(kind) or
            routine.measure_group != '' or routine.asynchronous or commands.len() < 3 or
            node.children.get(0).children.len() != 1 or self.has_precondition(routine)):
            return Ok(None)
        let parameter = routine.parameters.get(0)
        let initial = commands.get(0)
        let finish = commands.get(commands.len() - 1)
        if (initial.kind != 'VariableDeclaration' or initial.children.len() == 0 or self.node_kind(initial) != kind or
            finish.kind != 'ReturnStatement' or finish.children.len() != 1 or finish.children.get(0).kind != 'Identifier' or
            finish.children.get(0).value != initial.value):
            return Ok(None)
        let seed = initial.children.get(initial.children.len() - 1)
        if seed.kind not in ['IntegerLiteral', 'FloatLiteral', 'BooleanLiteral', 'CharLiteral']:
            return Ok(None)
        let position: int64 = 1
        let name = parameter.value
        let rebinding = commands.get(1)
        if rebinding.kind == 'VariableDeclaration' and rebinding.children.len() > 0:
            let source = rebinding.children.get(rebinding.children.len() - 1)
            if source.kind != 'Identifier' or source.value != name or self.node_kind(rebinding) != 'string':
                return Ok(None)
            name := rebinding.value
            position += 1
        let iteration = commands.get(position)
        if iteration.kind != 'ForStatement' or iteration.children.len() != 3:
            return Ok(None)
        let source = iteration.children.get(1)
        let bindings = iteration.children.get(0).children
        if source.kind != 'Identifier' or source.value != name or bindings.len() not in [1, 2]:
            return Ok(None)
        for binding in bindings:
            if binding.kind != 'IdentifierPattern' or binding.value in [name, parameter.value, initial.value]:
                return Ok(None)
        let steps = iteration.children.get(2).children
        if steps.len() == 0:
            return Ok(None)
        let prefix: list[Node] = []
        let suffix: list[Node] = []
        let operation = self.effect_key(reference)
        for index in (position + 1)..(commands.len() - 1):
            let statement = commands.get(index)
            if statement.kind != 'CallExpression' or statement.value != 'print' or not self.suspension_input_call(statement):
                return Ok(None)
            suffix.append(statement)
        let contract = try self.effect_operation(reference)
        if not self.suspension_value(contract.return_type):
            return Ok(None)
        let groups: list[Node] = []
        let segment: list[Node] = []
        let saved: list[Node] = []
        let names = [initial.value, name]
        for step in self.text_operand_steps(steps, operation, contract.return_type, placeholders):
            if step.kind == 'AssignmentExpression':
                let target = step.children.get(0)
                if target.kind != 'Identifier' or target.value not in names:
                    return Ok(None)
            else if step.kind == 'VariableDeclaration':
                if (step.children.len() == 0 or step.value in names or step.value == parameter.value or
                    not self.suspension_type(self.node_kind(step))):
                    return Ok(None)
                for binding in bindings:
                    if binding.value == step.value:
                        return Ok(None)
                names.append(step.value)
            else if step.kind in ['ConditionalStatement', 'BreakStatement', 'ContinueStatement']:
                if self.suspension_contains_return(step):
                    return Ok(None)
            else if step.kind != 'CallExpression':
                return Ok(None)
            if self.suspension_input_call(step):
                if groups.len() == 0:
                    prefix.append(step)
                else:
                    segment.append(step)
                if step.kind == 'VariableDeclaration':
                    saved.append(step)
                continue
            if step.kind not in ['AssignmentExpression', 'VariableDeclaration']:
                return Ok(None)
            let request = step.children.get(step.children.len() - 1)
            if (request.kind != 'PerformExpression' or request.children.len() != contract.parameter_types.len() + 1 or
                self.effect_key(request.children.get(request.children.len() - 1)) != operation):
                return Ok(None)
            for argument_index in 0..contract.parameter_types.len():
                let argument = request.children.get(argument_index)
                if not self.suspension_type(contract.parameter_types.get(argument_index)) or not self.suspension_input_call(argument):
                    return Ok(None)
            segment := [step]
            # Copy the list of references, not the syntax nodes. Later
            # declarations must never become visible at an earlier request.
            let visible: list[Node] = []
            for declaration in saved:
                visible.append(declaration)
            let captures = Node('Block', '', step.token, visible)
            groups.append(Node('EffectTextStage', '', step.token, [request, Node('Block', '', step.token, segment), captures]))
            if step.kind == 'VariableDeclaration':
                saved.append(step)
        if groups.len() == 0:
            return Ok(None)
        let request = groups.get(0).children.get(0)
        let before = Node('Block', '', iteration.token, prefix)
        let after = Node('Block', '', finish.token, suffix)
        let state = Node('EffectTextState', name, source.token, [source, parameter, before, after, reference, Node('Block', '', iteration.token, groups)])
        let subject = node.children.get(0)
        let start = self.managed_slots.len()
        let arguments = try self.call_arguments(subject, routine, self.scope, symbol(self.scope, routine.name))
        let text = arguments.get(0).value
        let value = try self.convert(try self.expression(seed), kind, seed)
        let key_value = encoding.hex(encoding.utf8(`{self.scope}:{routine.name}:{kind}`))
        let label = `.sigil.effect.loop.string.{key_value}.{node.token.line}.{node.token.column}.{self.next_label()}`
        let previous = self.effect_signal
        if previous == 'null':
            self.effect_signal := self.entry_slot('ptr')
            self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        let context = try self.clause_environment(clause, self.effect_handlers)
        let stage = EffectResumption { callback: `@{label}.resume`, returned: kind, argument: contract.return_type,
            handlers: '%handlers', signal: '%signal', frame: '%frame', original_used: '%used' }
        let _ = try self.emit_split_clause(label, clause, stage, self.effect_handlers, contract, 'null',
                                           environment=context, define_only=true)
        try self.emit_collection_fold(label, stage, 'string', bindings, initial, request,
                                      groups.get(groups.len() - 1).children.get(1).children, [], false, text_state=state)
        let ty = self.layouts.llvm_type(kind)
        let fields = `ptr {text}, i64 0, {ty} {value.value}, ptr {self.effect_handlers}, ptr {self.effect_signal}, ptr {context}`
        let result = self.output(`call {ty} @{label}.walk({fields}, ptr {text}, i64 0)`)
        try self.check_effect_abort()
        self.release_temporaries(start)
        self.effect_signal := previous
        return Ok(Operand { kind: kind, value: result })

    fn text_loop_exit(self, node: Node) -> bool:
        if node.kind in ['BreakStatement', 'ContinueStatement']:
            return true
        for child in node.children:
            if self.text_loop_exit(child):
                return true
        return false

    fn text_fold_input(self, label: string, state: Node, bindings: list[Node], item: Operand, index: string,
                       initial: Node, frame: string, shape: string, input_slot: int64) -> Result[None, CodegenError]:
        if bindings.len() == 2:
            self.bind(bindings.get(0).value, Operand { kind: 'int64', value: index })
        self.bind(bindings.get(bindings.len() - 1).value, item)
        try self.text_stage_commands(label, state, initial, frame, shape, input_slot, state.children.get(2))
        return self.save_text_locals(state, initial, frame, shape, input_slot, state.children.get(5).children.get(0))

    fn save_text_locals(self, state: Node, initial: Node, frame: string, shape: string,
                        input_slot: int64, successor: Node) -> Result[None, CodegenError]:
        let total = self.values.get(initial.value)
        let current = self.values.get(state.value)
        if total is not StorageSlot or current is not StorageSlot:
            return Err(unsupported(state))
        self.save_suspension_value(frame, shape, 3, self.load_slot(total, total.kind))
        self.save_suspension_value(frame, shape, input_slot, self.load_slot(current, 'string'))
        for index, captured_node in successor.children.get(2).children:
            let slot = self.values.get(captured_node.value)
            if slot is not StorageSlot:
                return Err(unsupported(captured_node))
            self.save_suspension_value(frame, shape, input_slot + 2 + index, self.load_slot(slot, slot.kind))
        return Ok(None)

    # The handler receives the operation's declared argument layout, independent
    # of the saved collection frame. Evaluate arguments once before dispatch.
    fn text_fold_payload(self, state: Node, request: Node) -> Result[string, CodegenError]:
        let operation = try self.effect_operation(state.children.get(4))
        if operation.parameter_types.len() == 0:
            return Ok('null')
        let shape = self.effect_argument_type(operation)
        let payload = self.suspended_payload(operation, shape)
        try self.save_operation_arguments(request, operation, shape, payload)
        return Ok(payload)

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

    # A second request in the same iteration resumes at the same character.
    # Copy the frame before changing either mutable slot. Another resume of
    # the first request must still see the old accumulator and text.
    fn emit_text_transition(self, label: string, active: EffectResumption, following: EffectResumption,
                            state: Node, bindings: list[Node], initial: Node, shape: string, kinds: list[string],
                            input_slot: int64, group: Node, successor: Node) -> Result[None, CodegenError]:
        let emitter = self.fold_continuation(active, group.children.get(0))
        emitter.bind_suspension_values('%frame', shape, kinds, bindings, offset=3 - bindings.len())
        emitter.bind_suspension_values('%frame', shape, kinds, [initial], offset=3)
        emitter.bind_suspension_values('%frame', shape, kinds, [state.children.get(1)])
        emitter.bind_suspension_values('%frame', shape, kinds, [state], offset=input_slot)
        emitter.bind_text_locals(shape, kinds, input_slot, group)
        try emitter.text_stage_commands(label, state, initial, '%frame', shape, input_slot, group.children.get(1))
        let frame = emitter.entry_slot(shape)
        let snapshot = emitter.output(`load {shape}, ptr %frame`)
        emitter.lines.append(`    store {shape} {snapshot}, ptr {frame}`)
        try emitter.save_text_locals(state, initial, frame, shape, input_slot, successor)
        let payload = try emitter.text_fold_payload(state, successor.children.get(0))
        let used = emitter.entry_slot('i1')
        emitter.lines.append(`    store i1 false, ptr {used}`)
        let next = EffectResumption { ...following, frame: frame, original_used: used }
        let args = emitter.split_clause_arguments(next, '%environment', payload, true)
        let ty = self.layouts.llvm_type(active.returned)
        let value = emitter.output(`call {ty} @{label}.clause({', '.join(args)})`)
        try emitter.check_effect_abort()
        try emitter.emit_return_value(Operand { kind: active.returned, value: value })
        let argument = self.layouts.payload_type(active.argument)
        let header = `internal {ty} {active.callback}({argument} %answer, ptr %handlers, ptr %signal, ptr %frame, ptr %environment)`
        self.native_declarations.set(active.callback, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(None)

    fn fold_continuation(self, active: EffectResumption, request: Node) -> ScalarFunction:
        let emitter = self.suspension_emitter(None)
        emitter.returns := active.returned
        emitter.effect_returns := true
        emitter.effect_handlers := '%handlers'
        emitter.effect_signal := '%signal'
        emitter.replaced_perform := request.token
        emitter.performed_value := active.argument
        return emitter

    # Each stage captures just the declarations already evaluated. The final
    # stage has the longest prefix. Locals follow the alias and byte cursor.
    fn bind_text_locals(self, shape: string, kinds: list[string], input_slot: int64, group: Node) -> None:
        self.bind_suspension_values('%frame', shape, kinds, group.children.get(2).children, offset=input_slot + 2)

    fn text_fold_stages(self, label: string, stage: EffectResumption, state: Node, bindings: list[Node],
                        initial: Node, shape: string, kinds: list[string], input_slot: int64) -> Result[EffectResumption, CodegenError]:
        let groups = state.children.get(5).children
        let active = stage
        for index in 1..groups.len():
            let next_stage = EffectResumption { ...stage, callback: `{stage.callback}.next.{index}` }
            try self.emit_text_transition(label, active, next_stage, state, bindings, initial, shape,
                                          kinds, input_slot, groups.get(index - 1), groups.get(index))
            active := next_stage
        return Ok(active)

    fn last_text_stage(self, state: Node) -> Node:
        let stages = state.children.get(5).children
        return stages.get(stages.len() - 1)

    # The final stage owns loop exits. Continue advances the saved cursor,
    # while break executes the post-loop statements exactly once.
    fn finish_fold_iteration(self, commands: list[Node], initial: Node, text_state: Option[Node]) -> Result[None, CodegenError]:
        let labels = LoopLabels { entry: 'advance', exit: 'stop', scope_start: self.managed_slots.len(),
                                  task_scope_depth: self.task_scopes.len() }
        self.loops.append(labels)
        let exits = try self.block(commands, scoped=true)
        let _ = self.loops.pop()
        if not exits:
            self.lines.append('    br label %advance')
        self.lines.append('stop:')
        if text_state is Node:
            if try self.block(text_state.children.get(3).children):
                return Err(unsupported(text_state))
        let result = self.values.get(initial.value)
        if result is not StorageSlot:
            return Err(unsupported(initial))
        try self.emit_return_value(self.load_slot(result, result.kind))
        self.lines.append('advance:')
        return Ok(None)

    # An exit before the first request or between two requests must bypass
    # the remaining handler calls. Emit both targets in the incoming scope:
    # the ordinary loop exit path releases declarations made by this stage.
    fn text_stage_commands(self, label: string, state: Node, initial: Node, frame: string,
                           shape: string, input_slot: int64, commands: Node) -> Result[None, CodegenError]:
        if not self.text_loop_exit(commands):
            if try self.block(commands.children, scoped=false):
                return Err(unsupported(commands))
            return Ok(None)
        let total = self.values.get(initial.value)
        let current = self.values.get(state.value)
        if total is not StorageSlot or current is not StorageSlot:
            return Err(unsupported(state))
        let labels = LoopLabels { entry: 'text.advance', exit: 'text.stop', scope_start: self.managed_slots.len(),
                                  task_scope_depth: self.task_scopes.len() }
        self.lines.append('    br label %text.commands')
        self.lines.append('text.stop:')
        if try self.block(state.children.get(3).children):
            return Err(unsupported(state))
        try self.emit_return_value(self.load_slot(total, total.kind))
        self.lines.append('text.advance:')
        let items_ptr = self.output(`getelementptr inbounds {shape}, ptr {frame}, i32 0, i32 0`)
        let items = self.output(`load ptr, ptr {items_ptr}`)
        let cursor_ptr = self.output(`getelementptr inbounds {shape}, ptr {frame}, i32 0, i32 1`)
        let cursor = self.output(`load i64, ptr {cursor_ptr}`)
        let following = self.output(`add i64 {cursor}, 1`)
        let bytes_ptr = self.output(`getelementptr inbounds {shape}, ptr {frame}, i32 0, i32 {input_slot + 1}`)
        let after = self.output(`load i64, ptr {bytes_ptr}`)
        let alias_value = self.load_slot(current, 'string')
        let accumulated = self.load_slot(total, total.kind)
        let ty = self.layouts.llvm_type(total.kind)
        let args = `ptr {items}, i64 {following}, {ty} {accumulated.value}, ptr %handlers, ptr %signal, ptr %environment`
        let answer = self.output(`call {ty} @{label}.walk({args}, ptr {alias_value.value}, i64 {after})`)
        try self.emit_return_value(Operand { kind: total.kind, value: answer })
        self.lines.append('text.commands:')
        self.loops.append(labels)
        let finished = try self.block(commands.children, scoped=false)
        let _ = self.loops.pop()
        if finished:
            # The remaining request is unreachable. Keep subsequent lowering
            # in a separate block so no instruction follows a terminator.
            self.lines.append('text.unreachable:')
        return Ok(None)
