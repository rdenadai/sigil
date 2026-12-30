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

    # A loop can reassign its text variable before performing an operation.
    # The iteration still reads the original source. Each continuation must
    # carry the variable's new value independently of that source and cursor.
    fn text_accumulator(self, node: Node, clause: Node, routine: Signature, reference: Node) -> Result[Option[Operand], CodegenError]:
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
        if seed.kind != 'IntegerLiteral':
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
        let body: list[Node] = []
        let suffix: list[Node] = []
        let operation = self.effect_key(reference)
        for step in steps:
            if body.len() == 0 and step.kind == 'AssignmentExpression' and step.children.get(0).kind == 'Identifier' and step.children.get(0).value == name and self.suspension_input_call(step.children.get(1)):
                prefix.append(step)
            else:
                body.append(step)
        for index in (position + 1)..(commands.len() - 1):
            let statement = commands.get(index)
            if statement.kind != 'CallExpression' or statement.value != 'print' or not self.suspension_input_call(statement):
                return Ok(None)
            suffix.append(statement)
        if body.len() not in [1, 2]:
            return Ok(None)
        let update = body.get(body.len() - 1)
        if update.kind != 'AssignmentExpression' or update.children.get(0).kind != 'Identifier' or update.children.get(0).value != initial.value:
            return Ok(None)
        let first = body.get(0)
        if body.len() == 2 and (first.kind != 'VariableDeclaration' or first.children.len() == 0 or
                               not self.suspension_input_call(update.children.get(1))):
            return Ok(None)
        let request = first.children.get(first.children.len() - 1)
        if body.len() == 1 and request.kind == 'BinaryExpression':
            # The left operand is a local scalar. Re-reading it in a cloned
            # frame cannot duplicate any work observable before suspension.
            let left = request.children.get(0)
            if left.kind != 'Identifier' or left.value != initial.value:
                return Ok(None)
            request := request.children.get(1)
        if (request.kind != 'PerformExpression' or request.children.len() not in [1, 2] or
            self.effect_key(request.children.get(request.children.len() - 1)) != operation):
            return Ok(None)
        if request.children.len() == 2:
            let argument = request.children.get(0)
            if argument.kind != 'Identifier' or argument.value != bindings.get(bindings.len() - 1).value:
                return Ok(None)
        let contract = try self.effect_operation(reference)
        if (contract.parameter_types.len() > 0 and contract.parameter_types != ['char'] or not self.suspension_value(contract.return_type)):
            return Ok(None)
        let before = Node('Block', '', iteration.token, prefix)
        let after = Node('Block', '', finish.token, suffix)
        let state = Node('EffectTextState', name, source.token, [source, parameter, before, after])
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
        try self.emit_collection_fold(label, stage, 'string', bindings, initial, request, body, [], false, text_state=state)
        let ty = self.layouts.llvm_type(kind)
        let fields = `ptr {text}, i64 0, {ty} {value.value}, ptr {self.effect_handlers}, ptr {self.effect_signal}, ptr {context}`
        let result = self.output(`call {ty} @{label}.walk({fields}, ptr {text}, i64 0)`)
        try self.check_effect_abort()
        self.release_temporaries(start)
        self.effect_signal := previous
        return Ok(Operand { kind: kind, value: result })

    fn text_fold_input(self, state: Node, bindings: list[Node], item: Operand, index: string) -> Result[Operand, CodegenError]:
        if bindings.len() == 2:
            self.bind(bindings.get(0).value, Operand { kind: 'int64', value: index })
        self.bind(bindings.get(bindings.len() - 1).value, item)
        if try self.block(state.children.get(2).children):
            return Err(unsupported(state))
        let slot = self.values.get(state.value)
        if slot is not StorageSlot:
            return Err(unsupported(state))
        return Ok(self.load_slot(slot, 'string'))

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
