    # Dispatch terminal resumptions in a loop. The resume request holds the
    # current answer, a pending flag and the existing consumed bit. A step
    # returns either a completed result or a new request, never both.
    #
    # Only fixed-size, by-value frames use this path. Each non-tail resume
    # starts a new dispatcher with a separate copy. Its caller's current
    # state remains live until that copy returns, including on abort.
    fn feedback_dispatch(self, label: string, first: EffectResumption, clause: Node,
                         suspension: EffectSuspension, discard: string) -> Result[bool, CodegenError]:
        if (clause.children.len() < 3 or not self.suspension_value(first.argument) or
            not self.suspension_value(first.returned)):
            return Ok(false)
        for kind in suspension.frame_kinds:
            if not self.suspension_value(kind):
                return Ok(false)
        let last = clause.children.get(clause.children.len() - 3)
        if (last.kind != 'ReturnStatement' or last.children.len() != 1 or
            last.children.get(0).kind != 'ResumeExpression'):
            return Ok(false)
        let step = Node(clause.kind, '@feedback.dispatch', clause.token, clause.children)
        let _ = try self.emit_split_clause(`{label}.step`, step, first, '', suspension.operation,
                                           'null', environment='%environment', define_only=true)
        let driver = self.suspension_emitter(None)
        let arg = self.layouts.payload_type(first.argument)
        let ty = self.layouts.llvm_type(first.returned)
        let layout = self.effect_storage_type(suspension.frame_kinds)
        let state = driver.entry_slot(layout)
        let copied = driver.output(`load {layout}, ptr %frame`)
        driver.lines.append(`    store {layout} {copied}, ptr {state}`)
        let shape = `\{ i1, i1, {arg} \}`
        let request = driver.entry_slot(shape)
        let ready = driver.output(`getelementptr inbounds {shape}, ptr {request}, i32 0, i32 1`)
        let payload = driver.output(`getelementptr inbounds {shape}, ptr {request}, i32 0, i32 2`)
        let pending = driver.entry_slot('i64')
        driver.lines.append(`    store i64 0, ptr {pending}`)
        driver.lines.append(`    store {arg} %answer, ptr {payload}`)
        driver.lines.append('    br label %dispatch')
        driver.lines.append('dispatch:')
        driver.lines.append(`    store i1 false, ptr {ready}`)
        let item = driver.output(`load {arg}, ptr {payload}`)
        let context = `ptr %handlers, ptr %signal, ptr {state}, ptr %environment, ptr {request}`
        let result = driver.output(`call {ty} {first.callback}.step({arg} {item}, {context})`)
        let again = driver.output(`load i1, ptr {ready}`)
        if suspension.cleanup.len() == 0:
            driver.lines.append(`    br i1 {again}, label %dispatch, label %complete`)
        else:
            # Fold cleanup has no local captures. Only a count is needed to
            # unwind the discarded originals after the terminal result.
            driver.lines.append(`    br i1 {again}, label %resume, label %unwind`)
            driver.lines.append('resume:')
            let used = driver.output(`load i1, ptr {request}`)
            let extra = driver.output(`select i1 {used}, i64 0, i64 1`)
            let depth = driver.output(`load i64, ptr {pending}`)
            let next = driver.output(`add i64 {depth}, {extra}`)
            driver.lines.append(`    store i64 {next}, ptr {pending}`)
            driver.lines.append('    br label %dispatch')
            driver.lines.append('unwind:')
            let remaining = driver.output(`load i64, ptr {pending}`)
            let done = driver.output(`icmp eq i64 {remaining}, 0`)
            driver.lines.append(`    br i1 {done}, label %complete, label %cleanup`)
            driver.lines.append('cleanup:')
            driver.lines.append(`    call void {discard}(ptr {state})`)
            let rest = driver.output(`sub i64 {remaining}, 1`)
            driver.lines.append(`    store i64 {rest}, ptr {pending}`)
            driver.lines.append('    br label %unwind')
        driver.lines.append('complete:')
        driver.lines.append(`    ret {ty} {result}`)
        let header = `internal {ty} {first.callback}({arg} %answer, ptr %handlers, ptr %signal, ptr %frame, ptr %environment)`
        self.native_declarations.set(first.callback, '\n'.join(driver.defined_function(header, driver.lines)))
        return Ok(true)

    fn request_feedback_resume(self, node: Node) -> Result[None, CodegenError]:
        let continuation = self.effect_resumption
        if continuation is not EffectResumption:
            return Err(unsupported(node))
        let source = node.children.get(0)
        let answer = try self.convert(try self.expression(source), continuation.argument, source)
        let arg = self.layouts.payload_type(continuation.argument)
        let shape = `\{ i1, i1, {arg} \}`
        let ready = self.output(`getelementptr inbounds {shape}, ptr %original_used, i32 0, i32 1`)
        let payload = self.output(`getelementptr inbounds {shape}, ptr %original_used, i32 0, i32 2`)
        if self.consuming_resumes.contains(`{node.token.line}:{node.token.column}`):
            self.lines.append('    store i1 true, ptr %original_used')
        self.lines.append(`    store i1 true, ptr {ready}`)
        self.lines.append(`    store {arg} {answer.value}, ptr {payload}`)
        try self.emit_return_value(Operand { kind: self.returns, value: 'zeroinitializer' })
        return Ok(None)
