    # A single suspension before any local state is allocated needs no heap
    # frame. A callback restarts from the suspended value, with the computation's
    # own cleanup on each resumption and again when its unused original is dropped.
    fn handle_single_suspension(self, node: Node, clause: Node, kind: string) -> Result[Operand, CodegenError]:
        let subject = node.children.get(0)
        if subject.kind != 'CallExpression' or self.local_or_global(subject.value) is StorageSlot:
            return Err(unsupported(clause))
        let computation = self.signatures.get(qualified(self.scope, subject.value))
        if (computation is not Signature or computation.generics.names.len() != 0 or computation.effects.len() == 0 or
            computation.body.len() == 0 or computation.return_type != kind or not self.suspension_value(kind) or
            computation.parameters.len() != subject.children.len()):
            return Err(unsupported(clause))
        for index in 0..subject.children.len():
            let argument = collection_argument(subject.children.get(index))
            if argument.kind not in ['Identifier', 'IntegerLiteral', 'BooleanLiteral', 'FloatLiteral', 'CharLiteral', 'ByteLiteral']:
                return Err(unsupported(argument))
            if not self.suspension_value(computation.parameter_types.get(index)):
                return Err(unsupported(argument))
        let commands = computation.body
        let statements = commands
        let cleanup: list[Node] = []
        if commands.len() == 1 and commands.get(0).kind == 'TryStatement':
            let wrapped = commands.get(0)
            if wrapped.children.len() != 2 or wrapped.children.get(1).kind != 'FinallyClause':
                return Err(unsupported(clause))
            cleanup := wrapped.children.get(1).children
            statements := wrapped.children.get(0).children
        let first = statements.get(0)
        if first.kind not in ['ReturnStatement', 'VariableDeclaration', 'ConstantDeclaration'] or first.children.len() == 0:
            return Err(unsupported(clause))
        let request = self.first_effect_suspension(first.children.get(first.children.len() - 1))
        if request is not Node:
            return Err(unsupported(clause))
        let count = clause.children.len()
        let bindings = clause.children.get(count - 1)
        if bindings.value == 'short':
            return Err(unsupported(clause))
        let reference = clause.children.get(count - 2)
        let operation_key = self.effect_key(reference)
        if self.effect_key(request.children.get(request.children.len() - 1)) != operation_key or self.count_effect_requests(commands, operation_key) != 1:
            return Err(unsupported(clause))
        let operation = try self.effect_operation(reference)
        if not self.suspension_value(operation.return_type):
            return Err(unsupported(clause))
        for parameter in operation.parameter_types:
            if not self.suspension_value(parameter):
                return Err(unsupported(clause))
        let source = self.kinds.get(key(subject.kind, subject.token, subject.value))
        if source is Annotation and source.reference_module != '' and source.reference_module != self.scope:
            return Err(unsupported(clause))

        let id = self.next_label()
        let signature = encoding.hex(encoding.utf8(`{self.scope}:{subject.value}:{kind}:{','.join(self.substitutions.values())}`))
        let label = `.sigil.effect.split.{signature}.{node.token.line}.{node.token.column}.{id}`
        let outer = self.effect_handlers
        let previous_signal = self.effect_signal
        if previous_signal == 'null':
            self.effect_signal := self.entry_slot('ptr')
            self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        let aborted = `effect_split_abort{id}`
        let done = `effect_split_done{id}`
        let identity = self.entry_slot('i8')
        let ty = self.layouts.llvm_type(kind)
        let result_slot = self.entry_slot(ty)
        let exit = EffectExit { key: identity, label: aborted, scope_start: self.managed_slots.len(),
                               try_depth: self.try_frames.len(), loop_depth: self.loops.len() }
        self.effect_exits.append(exit)
        for index in 1..node.children.len():
            let other = node.children.get(index)
            if other is not clause:
                self.effect_handlers := try self.install_effect_handler(other, kind, outer, identity, result_slot)

        let suspension = EffectSuspension(computation, operation, request, cleanup)
        let frame = try self.suspension_frame(computation, subject)
        let arguments = try self.operation_payload(label, frame, suspension)
        let original_used = self.entry_slot('i1')
        self.lines.append(`    store i1 false, ptr {original_used}`)
        let resumption = EffectResumption { callback: `@{label}.resumption`, argument: operation.return_type,
            returned: kind, handlers: self.effect_handlers, signal: self.effect_signal, original_used: original_used, frame: frame }
        let discard = `@{label}.discard`
        try self.emit_suspended_effect(resumption, discard, suspension)
        let result = try self.emit_split_clause(label, clause, resumption, outer, operation, arguments)
        let consumed = self.output(`load i1, ptr {original_used}`)
        self.lines.append(`    br i1 {consumed}, label %effect_split_join{id}, label %effect_split_discard{id}`)
        self.lines.append(`effect_split_discard{id}:`)
        self.lines.append(`    call void {discard}(ptr {frame})`)
        self.lines.append(`    br label %effect_split_join{id}`)
        self.lines.append(`effect_split_join{id}:`)
        try self.check_effect_abort()
        self.lines.append(`    store {ty} {result.value}, ptr {result_slot}`)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{aborted}:`)
        self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{done}:`)
        let _ = self.effect_exits.pop()
        self.effect_signal := previous_signal
        self.effect_handlers := outer
        return Ok(Operand { kind: kind, value: self.output(`load {ty}, ptr {result_slot}`) })

    fn suspension_value(self, kind: string) -> bool:
        return scalar(kind) and kind != 'none' and not self.needs_storage(kind)

    fn suspension_frame(self, signature: Signature, subject: Node) -> Result[string, CodegenError]:
        let frame_type = self.effect_argument_type(signature)
        let frame = self.entry_slot(frame_type)
        let label = symbol(signature.module_name, signature.name)
        let arguments = try self.call_arguments(subject, signature, signature.module_name, label)
        for index in 0..arguments.len():
            let value = arguments.get(index)
            let slot = self.output(`getelementptr inbounds {frame_type}, ptr {frame}, i32 0, i32 {index}`)
            self.lines.append(`    store {self.layouts.payload_type(value.kind)} {value.value}, ptr {slot}`)
        return Ok(frame)

    fn bind_suspension_values(self, payload: string, signature: Signature, bindings: list[Node]) -> None:
        let shape = self.effect_argument_type(signature)
        for index in 0..bindings.len():
            let kind = signature.parameter_types.get(index)
            let address = self.output(`getelementptr inbounds {shape}, ptr {payload}, i32 0, i32 {index}`)
            let value = self.output(`load {self.layouts.payload_type(kind)}, ptr {address}`)
            self.bind(bindings.get(index).value, Operand { kind: kind, value: value })

    fn operation_payload(self, label: string, frame: string, suspension: EffectSuspension) -> Result[string, CodegenError]:
        let operation = suspension.operation
        let shape = self.effect_argument_type(operation)
        let payload = self.entry_slot(shape)
        if operation.parameter_types.len() == 0:
            return Ok(payload)
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        emitter.returns := 'none'
        emitter.bind_suspension_values('%frame', suspension.computation, suspension.computation.parameters)
        for index in 0..operation.parameter_types.len():
            let node = suspension.request.children.get(index)
            let kind = operation.parameter_types.get(index)
            let value = try emitter.convert(try emitter.expression(node), kind, node)
            let address = emitter.output(`getelementptr inbounds {shape}, ptr %arguments, i32 0, i32 {index}`)
            emitter.lines.append(`    store {self.layouts.payload_type(kind)} {value.value}, ptr {address}`)
        try emitter.emit_return_value(Operand { kind: 'none', value: '0' })
        let callback = `@{label}.arguments`
        let header = `internal void {callback}(ptr %frame, ptr %arguments)`
        self.native_declarations.set(callback, '\n'.join(emitter.defined_function(header, emitter.lines)))
        self.lines.append(`    call void {callback}(ptr {frame}, ptr {payload})`)
        return Ok(payload)

    fn first_effect_suspension(self, node: Node) -> Option[Node]:
        if node.kind == 'PerformExpression':
            return node
        if node.kind in ['BinaryExpression', 'Parenthesized'] and node.children.len() != 0:
            return self.first_effect_suspension(node.children.get(0))
        return None

    fn count_effect_requests(self, commands: list[Node], operation: string) -> int64:
        let count: int64 = 0
        for node in commands:
            if node.kind == 'PerformExpression' and self.effect_key(node.children.get(node.children.len() - 1)) == operation:
                count += 1
            count += self.count_effect_requests(node.children, operation)
        return count

    fn emit_suspended_effect(self, resumption: EffectResumption, discard: string, suspension: EffectSuspension) -> Result[None, CodegenError]:
        let routine = suspension.computation
        let request = suspension.request
        let discarded = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                       self.element_types, self.native_declarations, self.global_slots)
        discarded.returns := 'none'
        discarded.bind_suspension_values('%frame', routine, routine.parameters)
        if try discarded.block(suspension.cleanup, scoped=false):
            return Err(unsupported(request))
        try discarded.emit_return_value(Operand { kind: 'none', value: '0' })
        self.native_declarations.set(discard, '\n'.join(discarded.defined_function(`internal void {discard}(ptr %frame)`, discarded.lines)))

        let continuation = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                          self.element_types, self.native_declarations, self.global_slots)
        continuation.returns := resumption.returned
        continuation.effect_returns := true
        continuation.effect_handlers := '%handlers'
        continuation.effect_signal := '%signal'
        continuation.replaced_perform := request.token
        continuation.performed_value := resumption.argument
        continuation.bind_suspension_values('%frame', routine, routine.parameters)
        if not (try continuation.block(routine.body, scoped=false)):
            return Err(unsupported(request))
        let argument = self.layouts.payload_type(resumption.argument)
        let header = `internal {self.layouts.llvm_type(resumption.returned)} {resumption.callback}({argument} %answer, ptr %handlers, ptr %signal, ptr %frame)`
        self.native_declarations.set(resumption.callback, '\n'.join(continuation.defined_function(header, continuation.lines)))
        return Ok(None)

    fn emit_split_clause(self, label: string, clause: Node, resumption: EffectResumption, outer: string,
                         operation: Signature, payload: string) -> Result[Operand, CodegenError]:
        let body: list[Node] = []
        let written: list[Node] = []
        let captures: set[string] = {}
        let excluded: set[string] = {}
        let bindings = clause.children.get(clause.children.len() - 1).children
        for binding in bindings:
            excluded.add(binding.value)
        for index in 0..(clause.children.len() - 2):
            let node = clause.children.get(index)
            written.append(node)
            let statement = node.kind == 'AbortExpression' ? Node('ReturnStatement', '', node.token, node.children) : node
            body.append(statement)
            self.collect_lambda_captures(statement, excluded, captures)
        let names: list[string] = []
        for name in captures:
            names.append(name)
        names.sort()
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        emitter.returns := resumption.returned
        emitter.consuming_resumes := last_resumes(written)
        emitter.substitutions := self.substitutions
        emitter.effect_returns := true
        emitter.effect_handlers := '%outside'
        emitter.effect_signal := '%signal'
        emitter.effect_resumption := EffectResumption { ...resumption, handlers: '%handlers', signal: '%signal',
            original_used: '%original_used', frame: '%frame' }
        emitter.bind_suspension_values('%arguments', operation, bindings)
        let parameters = ['ptr %outside', 'ptr %handlers', 'ptr %signal', 'ptr %original_used', 'ptr %frame', 'ptr %arguments']
        let arguments = [`ptr {outer}`, `ptr {resumption.handlers}`, `ptr {resumption.signal}`, `ptr {resumption.original_used}`,
                         `ptr {resumption.frame}`, `ptr {payload}`]
        for index in 0..names.len():
            let name = names.get(index)
            let slot = self.values.get(name)
            if slot is not StorageSlot:
                return Err(unsupported(clause))
            let address = `%captured{index}`
            parameters.append(`ptr {address}`)
            arguments.append(`ptr {slot.address}`)
            emitter.values.set(name, StorageSlot { ...slot, address: address })
        if not (try emitter.block(body, scoped=false)):
            return Err(unsupported(clause))
        let returned = self.layouts.llvm_type(resumption.returned)
        let callback = `@{label}.clause`
        let header = `internal {returned} {callback}({', '.join(parameters)})`
        self.native_declarations.set(callback, '\n'.join(emitter.defined_function(header, emitter.lines)))
        let value = self.output(`call {returned} {callback}({', '.join(arguments)})`)
        return Ok(Operand { kind: resumption.returned, value: value })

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
        let produced = self.output(`call {returned} {resumption.callback}({supplied} {argument.value}, {effect_state})`)
        self.release(argument)
        try self.check_effect_abort()
        return Ok(Operand { kind: resumption.returned, value: produced })
