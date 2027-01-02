    fn emit_error(self, error: Operand, node: Node) -> Result[None, CodegenError]:
        let depth = self.try_frames.len()
        loop depth > 0:
            let frame = self.try_frames.get(depth - 1)
            if frame.dispatch != '':
                let converted = try self.convert(error, frame.kind, node)
                let payload = Operand { ...converted, value: self.retain(converted), owned: true }
                let destination = ControlExit { payload: payload, label: frame.dispatch, address: frame.address,
                                               scope_start: frame.scope_start, try_depth: depth, loop_depth: frame.loop_depth,
                                               task_scope_depth: frame.task_scope_depth }
                return self.emit_control_exit(destination)
            depth -= 1
        let output = self.effect_clause_output
        let result_kind = output is EffectClauseOutput ? output.computation_kind : self.returns
        let parts = sum_parts(result_kind)
        if parts.len() != 2:
            return Err(unsupported(node))
        let converted = try self.convert(error, parts.get(1), node)
        let result = self.pack_result(result_kind, self.retain(converted), success=false)
        let payload = Operand { kind: result_kind, value: result, owned: true }
        if output is EffectClauseOutput:
            # A direct handler returns void to the dispatcher. Propagation
            # must finish its own cleanup before signaling that the handled
            # expression, not the resumed operation, receives this Err.
            let label = `handler_error{self.next_label()}`
            try self.emit_control_exit(ControlExit { payload: payload, label: label, address: output.result_slot })
            self.lines.append(`{label}:`)
            self.lines.append(`    store ptr {output.key}, ptr {self.effect_signal}`)
            self.lines.append('    ret void')
            return Ok(None)
        return self.emit_return_value(payload)

    fn emit_loop_exit(self, breaking: bool) -> Result[None, CodegenError]:
        let depth = self.loops.len()
        let loop_labels = self.loops.get(depth - 1)
        let target = breaking ? loop_labels.exit : loop_labels.entry
        let keep = self.try_frames.len()
        loop keep > 0 and self.try_frames.get(keep - 1).loop_depth >= depth:
            keep -= 1
        let transfer = ControlExit { payload: Operand { kind: 'none', value: '0' }, label: target,
                                     scope_start: loop_labels.scope_start, try_depth: keep, loop_depth: depth,
                                     task_scope_depth: loop_labels.task_scope_depth }
        return self.emit_control_exit(transfer)

    fn emit_control_exit(self, transfer: ControlExit) -> Result[None, CodegenError]:
        if self.task_scopes.len() <= transfer.task_scope_depth:
            return self.emit_control_exit_path(transfer)
        let outer = self.task_scopes
        self.task_scopes := outer.clone()
        loop self.task_scopes.len() > transfer.task_scope_depth:
            let scope = self.task_scopes.get(self.task_scopes.len() - 1)
            let _ = self.task_scopes.pop()
            let _ = self.close_task_scope(scope)
        let result = self.emit_control_exit_path(transfer)
        self.task_scopes := outer
        return result

    fn emit_control_exit_path(self, transfer: ControlExit) -> Result[None, CodegenError]:
        if self.try_frames.len() == transfer.try_depth and self.pending_exits.len() == 0:
            return self.emit_exit_target(transfer)
        # This branch may exit while other paths still need the current lexical state.
        let outer_slots = self.managed_slots
        let outer_names = self.values
        let outer_loops = self.loops
        let outer_frames = self.try_frames
        let suspended = self.pending_exits
        self.managed_slots := []
        for slot in outer_slots:
            self.managed_slots.append(slot)
        self.try_frames := []
        for frame in outer_frames:
            self.try_frames.append(frame)
        self.loops := []
        for labels in outer_loops:
            self.loops.append(labels)
        self.pending_exits := []
        for outer in suspended:
            # A catch entered inside this cleanup can still fall through to
            # the pending exit. Only a transfer out of the cleanup replaces it.
            let local_catch = transfer.address != '' and transfer.try_depth > outer.try_depth
            if not local_catch and outer.loop_depth >= transfer.loop_depth:
                self.release(outer.payload)
            else:
                self.pending_exits.append(outer)
        let transferred = false
        loop self.try_frames.len() > transfer.try_depth and not transferred:
            let frame = self.try_frames.get(self.try_frames.len() - 1)
            let _ = self.try_frames.pop()
            self.release_temporaries(frame.scope_start)
            self.values := frame.variables
            loop self.loops.len() > frame.loop_depth:
                let _ = self.loops.pop()
            self.pending_exits.append(ControlExit { payload: transfer.payload, loop_depth: frame.loop_depth,
                                                    try_depth: self.try_frames.len() })
            self.leave_finally(frame)
            transferred := try self.block(frame.cleanup)
            let _ = self.pending_exits.pop()
        if not transferred:
            try self.emit_exit_target(transfer)
        self.pending_exits := suspended
        self.try_frames := outer_frames
        self.loops := outer_loops
        self.values := outer_names
        self.managed_slots := outer_slots
        return Ok(None)

    fn emit_exit_target(self, transfer: ControlExit) -> Result[None, CodegenError]:
        if transfer.task_cancelled:
            self.release_function_values()
            self.lines.append(self.returns == 'none' ? '    ret void' : `    ret {self.layouts.llvm_type(self.returns)} zeroinitializer`)
            return Ok(None)
        if transfer.label == '':
            return self.emit_immediate_return(transfer.payload)
        if transfer.address != '':
            let value = transfer.payload
            self.lines.append(`    store {self.layouts.payload_type(value.kind)} {value.value}, ptr {transfer.address}`)
        self.unwind(transfer.scope_start)
        self.lines.append(`    br label %{transfer.label}`)
        return Ok(None)

    fn emit_try_statement(self, node: Node) -> Result[bool, CodegenError]:
        let cleanup: list[Node] = []
        let catchers: list[Node] = []
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        let inert = info is Annotation and info.reference_module == '@infallible-handler'
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if clause.kind == 'FinallyClause':
                cleanup := clause.children
            else if not inert:
                catchers.append(clause)
        let start = self.managed_slots.len()
        let label = self.next_label()
        let done = `try_cleanup{label}`
        let frame = TryFrame(self.values, cleanup, start, self.loops.len(), self.task_scopes.len())
        if catchers.len() != 0:
            let parts = sum_parts(self.returns)
            let kind = parts.len() == 2 ? parts.get(1) : self.effect_catch_kind
            if kind == '':
                return Err(unsupported(node))
            frame.kind := kind
            frame.dispatch := `try_catch{label}`
            frame.address := self.entry_slot(self.layouts.payload_type(frame.kind))
        if self.layouts.testing and cleanup.len() != 0:
            frame.registered := try self.register_finally(cleanup, label)
        self.try_frames.append(frame)
        let finished = try self.block(node.children.get(0).children)
        let _ = self.try_frames.pop()
        if not finished:
            self.lines.append(`    br label %{done}`)
        let caught = true
        if catchers.len() != 0:
            self.lines.append(`{frame.dispatch}:`)
            caught := try self.emit_catches(catchers, frame, done)
        if finished and caught:
            return Ok(true)
        self.lines.append(`{done}:`)
        self.leave_finally(frame)
        return self.block(cleanup)

    # A failed assertion does not unwind: in a test binary it jumps back here to run the `finally` block. The jump
    # finds the variables in memory, which an optimized function would not keep up to date.
    fn register_finally(self, cleanup: list[Node], label: string) -> Result[string, CodegenError]:
        self.native_declarations.set('sigil_test_finally_enter', 'declare ptr @sigil_test_finally_enter()')
        self.native_declarations.set('sigil_test_finally_leave', 'declare void @sigil_test_finally_leave(ptr)')
        self.native_declarations.set('sigil_test_finally_resume', 'declare void @sigil_test_finally_resume()')
        self.native_declarations.set('_setjmp', 'declare i32 @_setjmp(ptr) returns_twice')
        self.jumps_back := true
        let registered = self.output('call ptr @sigil_test_finally_enter()')
        let status = self.output(`call i32 @_setjmp(ptr {registered}) returns_twice`)
        let failed = self.output(`icmp ne i32 {status}, 0`)
        self.lines.append(`    br i1 {failed}, label %finally_failed{label}, label %finally_entered{label}`)
        self.lines.append(`finally_failed{label}:`)
        if not try self.block(cleanup):
            self.lines.append('    call void @sigil_test_finally_resume()')
            self.lines.append('    unreachable')
        self.lines.append(`finally_entered{label}:`)
        return Ok(registered)

    fn leave_finally(self, frame: TryFrame) -> None:
        if frame.registered != '':
            self.lines.append(`    call void @sigil_test_finally_leave(ptr {frame.registered})`)

    # The frame of a `catch` clause: it has the `finally` of its `try`, and catches nothing.
    fn inner_frame(self, frame: TryFrame) -> TryFrame:
        let inner = TryFrame(frame.variables, frame.cleanup, frame.scope_start, frame.loop_depth, frame.task_scope_depth)
        inner.registered := frame.registered
        return inner

    fn emit_catches(self, clauses: list[Node], frame: TryFrame, done: string) -> Result[bool, CodegenError]:
        let outer = self.values
        let kind = frame.kind
        let reason = self.output(`load {self.layouts.payload_type(kind)}, ptr {frame.address}`)
        let borrowed = Operand { kind: kind, value: reason }
        let all_return = true
        for index in 0..clauses.len():
            let clause = clauses.get(index)
            let rejected = `{frame.dispatch}.next{index}`
            let names: map[string, Operand] = {}
            let rests: list[ListRestBinding] = []
            let catch_all = true
            if clause.children.len() > 1:
                let written = clause.children.get(0)
                let pattern = catch_payload_pattern(written)
                let annotation = self.kinds.get(key(pattern.kind, pattern.token, pattern.value))
                if pattern.kind == 'Identifier':
                    if pattern.value != '_':
                        names.set(pattern.value, borrowed)
                else:
                    catch_all := (pattern.kind == 'WildcardPattern' or pattern.kind == 'IdentifierPattern' and
                                  (annotation is not Annotation or annotation.variant == ''))
                    try self.test_pattern(pattern, borrowed, rejected, names, rests)
            self.values := outer.clone()
            if self.needs_storage(kind):
                self.managed_slots.append(StorageSlot { kind: kind, address: frame.address })
            for name, value in names:
                self.bind(name, value)
            for binding in rests:
                self.bind(binding.pattern.value, self.copy_pattern_tail(binding))
            self.try_frames.append(self.inner_frame(frame))
            let returned = try self.block(clause.children.get(clause.children.len() - 1).children, scoped=false)
            let _ = self.try_frames.pop()
            if not returned:
                self.unwind(frame.scope_start)
                self.lines.append(`    br label %{done}`)
                all_return := false
            loop self.managed_slots.len() > frame.scope_start:
                let _ = self.managed_slots.pop()
            self.values := outer
            if catch_all:
                return Ok(all_return)
            self.lines.append(`{rejected}:`)
        # Run this try's finally before forwarding an unmatched error.
        self.try_frames.append(self.inner_frame(frame))
        try self.emit_error(Operand { ...borrowed, owned: true }, clauses.get(clauses.len() - 1))
        let _ = self.try_frames.pop()
        return Ok(all_return)
