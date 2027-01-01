    fn recursive_accumulator(self, routine: Signature, branches: list[Node]) -> Option[RecursiveAccumulator]:
        let kind = routine.return_type
        if kind not in ['int8', 'int32', 'int64']:
            return None
        let first = branches.get(1)
        let other = branches.get(2)
        let recurses_when_true = first.kind == 'BinaryExpression'
        let addition = recurses_when_true ? first : other
        let request = recurses_when_true ? other : first
        if addition.kind != 'BinaryExpression' or addition.token.value != '+' or self.node_kind(addition) != kind:
            return None
        let recursive = addition.children.get(0)
        let added = addition.children.get(1)
        if not self.recursive_terminal_shapes(routine, recursive, request) or self.node_kind(added) != kind:
            return None
        # Reading an integer literal or this call's scalar parameter cannot
        # observe changes made by the child or by an effect handler.
        if added.kind == 'Identifier':
            let parameter_names: set[string] = {}
            for parameter in routine.parameters:
                parameter_names.add(parameter.value)
            if not parameter_names.contains(added.value):
                return None
        else if added.kind != 'IntegerLiteral':
            return None
        return RecursiveAccumulator(routine, branches.get(0), recurses_when_true, recursive, addition, request)

    fn recursive_finally_accumulator(self, routine: Signature, subject: Node) -> Option[RecursiveAccumulator]:
        if routine.body.len() != 1 or routine.parameters.len() != 1 or routine.parameter_types.get(0) != routine.return_type:
            return None
        let command = routine.body.get(0)
        if command.kind != 'TryStatement' or command.children.len() != 2 or command.children.get(1).kind != 'FinallyClause':
            return None
        let cleanup = command.children.get(1).children
        let parameter = routine.parameters.get(0).value
        for statement in cleanup:
            let reference = self.kinds.get(key(statement.kind, statement.token, statement.value))
            if (statement.kind != 'CallExpression' or statement.value != 'print' or statement.children.len() != 1 or
                self.signatures.get(qualified(self.scope, 'print')) is Signature or
                reference is Annotation and reference.reference_module != ''):
                return None
            let argument = statement.children.get(0)
            if not self.tail_capture_quiet(argument) or not self.recursive_cleanup_parameter(argument, parameter):
                return None
        let branches = self.recursive_return_branches(routine, subject, command.children.get(0).children)
        if branches.len() == 0:
            return None
        let plan = self.recursive_accumulator(routine, branches)
        if plan is not RecursiveAccumulator:
            return None
        let added = plan.addition.children.get(1)
        if added.kind != 'Identifier' or added.value != parameter:
            return None
        plan.cleanup := cleanup
        return plan

    fn recursive_cleanup_parameter(self, node: Node, parameter: string) -> bool:
        if node.kind == 'Identifier' and node.value != parameter or node.token.kind in ['++', '--']:
            return false
        for child in node.children:
            if not self.recursive_cleanup_parameter(child, parameter):
                return false
        return true

    fn capture_recursive_accumulator(self, subject: Node, operation: Signature, shape: string, payload: string,
                                     plan: RecursiveAccumulator) -> Result[string, CodegenError]:
        let routine = plan.routine
        let label = symbol(routine.module_name, routine.name)
        let inputs = try self.call_arguments(subject, routine, routine.module_name, label)
        let kind = routine.return_type
        let empty = Node('ListLiteral', '', subject.token, [])
        let pending = try self.list_literal(empty, `list[{kind}]`)
        self.hold_temporary(pending)

        let original_names = self.values
        self.values := {}
        for index in 0..inputs.len():
            self.bind(routine.parameters.get(index).value, inputs.get(index))
        let group = self.next_label()
        let test = `recursive_accumulation_test{group}`
        let advance = `recursive_accumulation_advance{group}`
        let base_case = `recursive_accumulation_base{group}`
        let element = self.entry_slot(self.layouts.element_storage_type(kind))
        self.lines.append(`    br label %{test}`)
        self.lines.append(`{test}:`)
        let condition = try self.condition(plan.condition)
        let yes = plan.recurses_when_true ? advance : base_case
        let no = plan.recurses_when_true ? base_case : advance
        self.lines.append(`    br i1 {condition}, label %{yes}, label %{no}`)
        self.lines.append(`{advance}:`)
        let next = try self.call_arguments(plan.recursive, routine, routine.module_name, label)
        let added = try self.expression(plan.addition.children.get(1))
        self.append_recursive_value(pending.value, element, added, plan.addition.token)
        for index in 0..next.len():
            let name = routine.parameters.get(index).value
            let slot = self.values.get(name)
            if slot is not StorageSlot:
                return Err(unsupported(plan.recursive))
            let value = next.get(index)
            self.lines.append(`    store {self.layouts.payload_type(value.kind)} {value.value}, ptr {slot.address}`)
        self.lines.append(`    br label %{test}`)
        self.lines.append(`{base_case}:`)
        try self.save_operation_arguments(plan.request, operation, shape, payload)
        if plan.cleanup.len() != 0:
            let parameter = self.values.get(routine.parameters.get(0).value)
            if parameter is not StorageSlot:
                return Err(unsupported(plan.request))
            self.append_recursive_value(pending.value, element, self.load_slot(parameter, kind), plan.request.token)
        self.values := original_names
        return Ok(pending.value)

    fn append_recursive_value(self, sequence: string, slot: string, value: Operand, token: Token) -> None:
        self.store_element(slot, value.kind, value.value)
        let appended = self.output(`call i8 @sigil_list_append(ptr {sequence}, ptr {slot})`)
        self.check_status(appended, token)

    fn emit_recursive_accumulator(self, resumption: EffectResumption, discard: string,
                                  plan: RecursiveAccumulator) -> Result[None, CodegenError]:
        # Each resume sees the same immutable trail. Its last entry is the
        # base frame when cleanup is present; discard visits it without adding.
        let cleanup = ''
        if plan.cleanup.len() != 0:
            cleanup := `{resumption.callback}.cleanup`
            try self.define_recursive_cleanup(cleanup, plan)
            try self.emit_recursive_traversal(discard, plan, cleanup, resumes=false)
        else:
            self.native_declarations.set(discard, `define internal void {discard}(ptr %frame) \{ ret void \}`)
        return self.emit_recursive_traversal(resumption.callback, plan, cleanup, resumes=true)

    fn define_recursive_cleanup(self, label: string, plan: RecursiveAccumulator) -> Result[None, CodegenError]:
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        emitter.returns := 'none'
        let kind = plan.routine.return_type
        let parameter = plan.routine.parameters.get(0).value
        emitter.bind(parameter, Operand { kind: kind, value: '%remaining' })
        if try emitter.block(plan.cleanup, scoped=false):
            return Err(unsupported(plan.request))
        try emitter.emit_return_value(Operand { kind: 'none', value: '0' })
        let header = `internal void {label}({self.layouts.payload_type(kind)} %remaining)`
        self.native_declarations.set(label, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(None)

    fn recursive_trail_value(self, element: string, position: string, kind: string, token: Token) -> string:
        let status = self.output(`call i8 @sigil_list_get(ptr %frame, i64 {position}, ptr {element})`)
        let list_value = Operand { kind: `list[{kind}]`, value: '%frame' }
        self.check_indexed_status(status, list_value, position, 'get', token)
        return self.load_element(element, kind)

    fn emit_recursive_traversal(self, label: string, plan: RecursiveAccumulator, cleanup: string,
                                resumes: bool) -> Result[None, CodegenError]:
        let continuation = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                          self.element_types, self.native_declarations, self.global_slots)
        let kind = plan.routine.return_type
        continuation.returns := resumes ? kind : 'none'
        let ty = self.layouts.payload_type(kind)
        let count = continuation.entry_slot('i64')
        let sum = resumes ? continuation.entry_slot(ty) : ''
        let element = continuation.entry_slot(self.layouts.element_storage_type(kind))
        let length = continuation.list_length('%frame')
        let parents = length
        if resumes and cleanup != '':
            parents := continuation.output(`sub i64 {length}, 1`)
            let base = continuation.recursive_trail_value(element, parents, kind, plan.request.token)
            continuation.lines.append(`    call void {cleanup}({ty} {base})`)
        continuation.lines.append(`    store i64 {parents}, ptr {count}`)
        if resumes:
            continuation.lines.append(`    store {ty} %answer, ptr {sum}`)
        continuation.lines.append('    br label %recursive_accumulation_fold')
        continuation.lines.append('recursive_accumulation_fold:')
        let remaining = continuation.output(`load i64, ptr {count}`)
        let done = continuation.output(`icmp eq i64 {remaining}, 0`)
        continuation.lines.append(`    br i1 {done}, label %recursive_accumulation_return, label %recursive_accumulation_add`)
        continuation.lines.append('recursive_accumulation_add:')
        let position = continuation.output(`sub i64 {remaining}, 1`)
        let right = continuation.recursive_trail_value(element, position, kind, plan.addition.token)
        if resumes:
            let left = continuation.output(`load {ty}, ptr {sum}`)
            let result = try continuation.integer_binary(plan.addition, kind, '+', left, right)
            continuation.lines.append(`    store {ty} {result.value}, ptr {sum}`)
        if cleanup != '':
            continuation.lines.append(`    call void {cleanup}({ty} {right})`)
        continuation.lines.append(`    store i64 {position}, ptr {count}`)
        continuation.lines.append('    br label %recursive_accumulation_fold')
        continuation.lines.append('recursive_accumulation_return:')
        let header = `internal void {label}(ptr %frame)`
        if resumes:
            let value = continuation.output(`load {ty}, ptr {sum}`)
            try continuation.emit_return_value(Operand { kind: kind, value: value })
            header := `internal {ty} {label}({ty} %answer, ptr %handlers, ptr %signal, ptr %frame)`
        else:
            try continuation.emit_return_value(Operand { kind: 'none', value: '0' })
        self.native_declarations.set(label, '\n'.join(continuation.defined_function(header, continuation.lines)))
        return Ok(None)

    # Two common recurrences have no changing state except a signed
    # countdown. Keep reference parameters in the ordinary suspension
    # frame: reads through them after a request must see handler writes.
    fn expose_recursive_operand(self, routine: Signature, commands: list[Node], subject: Node,
                                placeholders: list[string]) -> list[Node]:
        if (commands.len() not in [1, 3] or commands.get(0).kind != 'ConditionalStatement' or
            routine.parameter_types.len() == 0 or routine.parameter_types.len() != subject.children.len() or
            routine.return_type not in ['int32', 'int64'] or routine.measure_group != '' or routine.asynchronous or
            self.has_precondition(routine)):
            return commands
        let choice = commands.get(0)
        let branch = choice.children.get(0)
        if (branch.kind != 'IfStatement' or branch.children.len() != 2 or branch.children.get(1).children.len() != 1):
            return commands
        let check = branch.children.get(0)
        let first = branch.children.get(1).children.get(0)
        if (first.kind != 'ReturnStatement' or first.children.len() != 1 or check.kind != 'LogicalExpression' or
            check.children.get(0).kind != 'Identifier' or check.children.get(1).kind != 'IntegerLiteral' or
            check.children.get(1).value != '0'):
            return commands
        let name = check.children.get(0)
        let position = routine.parameter_index(name.value)
        if position < 0 or routine.parameter_types.get(position) != routine.return_type:
            return commands
        if commands.len() == 3 and choice.children.len() == 1 and check.value == '==':
            return self.expand_counted_calls(routine, commands, subject, first, placeholders)
        if (commands.len() != 1 or choice.children.len() != 2 or check.value != '>' or
            choice.children.get(1).kind != 'ElseStatement' or choice.children.get(1).children.len() != 1):
            return commands
        let addition = first.children.get(0)
        let last = choice.children.get(1).children.get(0)
        if (addition.kind != 'BinaryExpression' or addition.token.value != '+' or
            addition.children.get(1).kind != 'IntegerLiteral' or addition.children.get(1).value != '1' or
            not self.countdown_call(routine, addition.children.get(0), position) or
            last.kind != 'ReturnStatement' or last.children.len() != 1):
            return commands
        let base = last.children.get(0)
        if (base.kind != 'BinaryExpression' or base.children.get(0).kind != 'PerformExpression' or
            base.children.get(0).children.len() != 1 or self.references_loop_index([base], name.value) or
            not self.suspension_input_call(base.children.get(1)) or self.node_kind(base) != routine.return_type):
            return commands
        # Adding a positive unit on every unwind is monotone. One checked
        # addition traps exactly when one of those unit additions would.
        let output: list[Node] = []
        let value = self.stage_binding(base, routine.return_type, output, placeholders)
        let sum = Node(addition.kind, addition.value, addition.token, [value, name])
        let result = Node(first.kind, first.value, first.token, [sum])
        let block = Node('Block', '', branch.token, [result])
        let arm = Node(branch.kind, branch.value, branch.token, [check, block])
        output.append(Node(choice.kind, choice.value, choice.token, [arm]))
        output.append(Node(last.kind, last.value, last.token, [value]))
        return output

    fn countdown_call(self, routine: Signature, call: Node, position: int64) -> bool:
        if call.kind != 'CallExpression' or call.value != routine.name or call.children.len() != routine.parameters.len():
            return false
        let info = self.kinds.get(key(call.kind, call.token, call.value))
        if info is not Annotation or info.reference_module != self.scope or info.reference_name != routine.name:
            return false
        for index in 0..call.children.len():
            let input = call.children.get(index)
            if index == position:
                if (input.kind != 'BinaryExpression' or input.token.value != '-' or input.children.get(1).kind != 'IntegerLiteral' or
                    input.children.get(1).value != '1'):
                    return false
                input := input.children.get(0)
            if input.kind != 'Identifier' or input.value != routine.parameters.get(index).value:
                return false
        return true

    # When the request precedes recursion, each resume must enter a
    # distinct remaining call. Keep checked operations right-associated
    # and bound compile-time expansion just as for small literal ranges.
    fn expand_counted_calls(self, routine: Signature, commands: list[Node], subject: Node, base: Node,
                            placeholders: list[string]) -> list[Node]:
        if routine.parameters.len() != 1 or base.children.get(0).kind != 'IntegerLiteral':
            return commands
        let bound = subject.children.get(0)
        let stored = commands.get(1)
        let finish = commands.get(2)
        if (bound.kind != 'IntegerLiteral' or not self.positive_loop_count(bound.value) or int64(bound.value) > 8 or
            stored.kind != 'VariableDeclaration' or stored.children.len() == 0 or self.node_kind(stored) != routine.return_type or
            finish.kind != 'ReturnStatement' or finish.children.len() != 1):
            return commands
        let request = stored.children.get(stored.children.len() - 1)
        let expression = finish.children.get(0)
        if (request.kind != 'PerformExpression' or request.children.len() != 1 or
            self.node_kind(request) != routine.return_type or expression.kind != 'BinaryExpression' or
            expression.children.get(0).kind != 'Identifier' or expression.children.get(0).value != stored.value or
            not self.countdown_call(routine, expression.children.get(1), 0)):
            return commands
        let output: list[Node] = []
        let answers: list[Node] = []
        for index in 0..int64(bound.value):
            answers.append(self.stage_binding(request, routine.return_type, output, placeholders))
        let value = base.children.get(0)
        for index in 0..answers.len():
            let left = answers.get(answers.len() - index - 1)
            value := Node(expression.kind, expression.value, expression.token, [left, value])
        output.append(Node(finish.kind, finish.value, finish.token, [value]))
        return output
