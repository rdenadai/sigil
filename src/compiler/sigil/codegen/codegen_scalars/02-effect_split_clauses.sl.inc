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
