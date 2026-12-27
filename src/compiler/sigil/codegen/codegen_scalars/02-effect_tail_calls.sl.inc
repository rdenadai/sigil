    fn tail_capture_quiet(self, node: Node) -> bool:
        if node.kind == 'TemplateText':
            return true
        let kind = self.node_kind(node)
        if kind != 'string' and not self.suspension_value(kind):
            return false
        if node.kind not in ['Identifier', 'IntegerLiteral', 'FloatLiteral', 'BooleanLiteral', 'CharLiteral', 'ByteLiteral',
                             'StringLiteral', 'StringTemplate', 'UnaryExpression', 'BinaryExpression',
                             'Parenthesized', 'LogicalExpression']:
            return false
        for child in node.children:
            if not self.tail_capture_quiet(child):
                return false
        return true

    # The tail position leaves no user computation after the request. The
    # internal effect exit brings only the retained payload back to the split.
    fn capture_tail_perform(self, label: string, subject: Node, closure: Option[StorageSlot], operation: Signature,
                               request: Node, payload: string) -> Result[None, CodegenError]:
        let callback = `@{label}.capture`
        let shape = '{ ptr, ptr, ptr }'
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        let destination = emitter.effect_capture(shape, 0)
        let signal = emitter.effect_capture(shape, 1)
        let identity = emitter.effect_capture(shape, 2)
        let arguments = self.effect_argument_type(operation)
        for index in 0..operation.parameter_types.len():
            let kind = operation.parameter_types.get(index)
            let ty = self.layouts.payload_type(kind)
            let slot = emitter.output(`getelementptr inbounds {arguments}, ptr %arguments, i32 0, i32 {index}`)
            let value = emitter.output(`load {ty}, ptr {slot}`)
            let borrowed = Operand { kind: kind, value: value }
            let target = emitter.output(`getelementptr inbounds {arguments}, ptr {destination}, i32 0, i32 {index}`)
            emitter.lines.append(`    store {ty} {emitter.retain(borrowed)}, ptr {target}`)
        emitter.lines.append(`    store ptr {identity}, ptr {signal}`)
        emitter.lines.append('    ret void')
        let header = `internal void {callback}(ptr %environment, ptr %arguments, ptr %resumed)`
        self.native_declarations.set(callback, '\n'.join(emitter.defined_function(header, emitter.lines)))

        let outer = self.effect_handlers
        let exit_key = self.entry_slot('i8')
        let environment = self.entry_slot(shape)
        let captures = [payload, self.effect_signal, exit_key]
        for index in 0..captures.len():
            let address = self.output(`getelementptr inbounds {shape}, ptr {environment}, i32 0, i32 {index}`)
            self.lines.append(`    store ptr {captures.get(index)}, ptr {address}`)
        let frame = self.entry_slot(EFFECT_HANDLER)
        let reference = request.children.get(request.children.len() - 1)
        let entry = [outer, self.effect_key(reference), callback, environment]
        for index in 0..entry.len():
            let address = self.output(`getelementptr inbounds {EFFECT_HANDLER}, ptr {frame}, i32 0, i32 {index}`)
            self.lines.append(`    store ptr {entry.get(index)}, ptr {address}`)
        self.effect_handlers := frame
        let done = `tail_effect_capture{self.next_label()}`
        self.effect_exits.append(EffectExit { key: exit_key, label: done, scope_start: self.managed_slots.len(),
                                              try_depth: self.try_frames.len(), loop_depth: self.loops.len(),
                                              task_scope_depth: self.task_scopes.len() })
        if closure is StorageSlot:
            self.release(try self.call_value(subject, closure, closure.kind))
        else:
            self.release(try self.expression(subject))
        self.lines.append('    unreachable')
        self.lines.append(`{done}:`)
        self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        let _ = self.effect_exits.pop()
        self.effect_handlers := outer
        return Ok(None)

    fn recursive_return_branches(self, routine: Signature, subject: Node, body: list[Node]) -> list[Node]:
        if (body.len() not in [1, 2] or routine.measure_group != '' or routine.asynchronous or
            subject.children.len() != routine.parameter_types.len()):
            return []
        # Omitted defaults could suspend before entry. Restrict this proof to
        # explicit positional arguments with no effects of their own.
        for argument in subject.children:
            if not self.tail_capture_quiet(argument):
                return []
        for parameter in routine.parameter_types:
            if not self.suspension_value(parameter):
                return []
        let condition = body.get(0)
        if condition.kind != 'ConditionalStatement':
            return []
        let branches = condition.children
        if branches.len() + body.len() != 3:
            return []
        let first = branches.get(0)
        let branch = first.children.get(1).children
        if not self.tail_capture_quiet(first.children.get(0)) or branch.len() != 1:
            return []
        let alternative = body.len() == 2 ? [body.get(1)] : branches.get(1).children
        if alternative.len() != 1 or body.len() == 1 and branches.get(1).kind != 'ElseStatement':
            return []
        let left = branch.get(0)
        let right = alternative.get(0)
        if (left.kind != 'ReturnStatement' or left.children.len() != 1 or
            right.kind != 'ReturnStatement' or right.children.len() != 1):
            return []
        return [first.children.get(0), left.children.get(0), right.children.get(0)]

    fn recursive_terminal_shapes(self, routine: Signature, recursive: Node, request: Node) -> bool:
        if recursive.kind != 'CallExpression' or recursive.value != routine.name or request.kind != 'PerformExpression':
            return false
        let annotation = self.kinds.get(key(recursive.kind, recursive.token, recursive.value))
        if annotation is not Annotation or annotation.reference_module != self.scope or annotation.reference_name != routine.name:
            return false
        if (recursive.children.len() != routine.parameter_types.len() or self.node_kind(recursive) != routine.return_type or
            self.node_kind(request) != routine.return_type):
            return false
        for argument in recursive.children:
            if not self.tail_capture_quiet(argument):
                return false
        for index in 0..(request.children.len() - 1):
            if not self.tail_capture_quiet(request.children.get(index)):
                return false
        return true

    # This shape has no saved parent frames. Every recursive branch returns
    # its callee's value directly and the base case returns the operation.
    fn tail_recursive_request(self, routine: Signature, branches: list[Node]) -> Option[Node]:
        let first = branches.get(1)
        let other = branches.get(2)
        let recursive = first.kind == 'CallExpression' ? first : other
        let request = first.kind == 'PerformExpression' ? first : other
        return self.recursive_terminal_shapes(routine, recursive, request) ? request : None

    fn handle_recursive_effect(self, node: Node, clause: Node, kind: string, request: Node,
                               accumulator: Option[RecursiveAccumulator] = None) -> Result[Operand, CodegenError]:
        let reference = clause.children.get(clause.children.len() - 2)
        let bindings = clause.children.get(clause.children.len() - 1)
        if bindings.value == 'short' or self.effect_key(reference) != self.effect_key(request.children.get(request.children.len() - 1)):
            return Err(unsupported(clause))
        let operation = try self.effect_operation(reference)
        let returned = Node('ReturnStatement', '', request.token, [request])
        let computation = Signature('', request.token, [], [], kind, [returned], GenericParameters())
        let suspension = EffectSuspension(computation, operation, request, [], [], [], 0, [returned], [], None,
                                          capture_tail_call=accumulator is None, accumulator=accumulator)
        return self.emit_suspension(node, clause, kind, suspension)
