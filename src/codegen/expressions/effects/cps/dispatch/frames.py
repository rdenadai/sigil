"""Heap frames that hold a handler's pending resumes."""

from llvmlite import ir

from src.codegen.expressions.effects.worklist import CLONE, RELEASE

COMPLETED, SUSPENDED, ABORTED, RESUMING = (ir.Constant(ir.IntType(8), tag) for tag in range(4))
# Reported by a join function to the loop function that called it; see flow/loops/quiet.py.
REPEATING = ir.Constant(ir.IntType(8), 4)

# Fields of a pending resume. The resumed outcome is read once, when it is pushed.
NEXT, COPIED, REQUEST, ENVIRONMENT, CONTINUATION, RESUMED = range(6)


class DispatchFrameCPSCodegenMixin:
    # Set while emitting clause code whose outcome goes straight back to a loop.
    _cps_resume_request = None

    def _cps_dispatch_pending_type(self, outcome_type):
        pointer = ir.IntType(8).as_pointer()
        return ir.LiteralStructType((pointer, pointer, pointer, pointer, pointer, outcome_type))

    def _cps_dispatch_field(self, frame, index):
        zero = ir.Constant(ir.IntType(32), 0)
        return self._builder.gep(frame, (zero, ir.Constant(ir.IntType(32), index)))

    def _cps_dispatch_frame_action(self, name, action):
        """Visit a pending resume; every outcome type shares the pointer prefix."""
        function = self.module.globals.get(name)
        if function is not None:
            return function
        pointer = ir.IntType(8).as_pointer()
        function = ir.Function(self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name=name)
        function.linkage = "private"
        saved_builder = self._builder
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        try:
            frame = self._builder.bitcast(function.args[0], ir.LiteralStructType((pointer,) * 5).as_pointer())
            owned = (ENVIRONMENT, NEXT) if action == CLONE else (COPIED, REQUEST, ENVIRONMENT, NEXT)
            slots = [self._cps_dispatch_field(frame, index) for index in owned]
            actions = [(self._builder.load(slot), slot, action) for slot in slots]
            if action == CLONE:
                # Every clone of the stack abandons the same original request.
                request = self._builder.load(self._cps_dispatch_field(frame, REQUEST))
                self._builder.call(self._cps_dispatch_hold(), (request,))
            self._emit_cps_frame_actions(actions)
            self._builder.ret_void()
        finally:
            self._builder = saved_builder
        return function

    def _cps_dispatch_hold(self):
        pointer = ir.IntType(8).as_pointer()
        return self.module.globals.get("sigil_effect_frame_hold") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_hold"
        )

    def _emit_cps_resume_request(self, name, outcome_type):
        """Emit the function that hands one resume to the dispatch loop."""
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(32)
        frame_type = self._cps_dispatch_pending_type(outcome_type)
        request = ir.Function(
            self.module, ir.FunctionType(outcome_type, (outcome_type, pointer, pointer, pointer, pointer)), name=name
        )
        request.linkage = "private"
        retain = self._cps_dispatch_frame_action(".sigil.effect.pending.retain", CLONE)
        drop = self._cps_dispatch_frame_action(".sigil.effect.pending.release", RELEASE)
        _, _, allocate = self._cps_clause_runtime()
        saved_builder = self._builder
        self._builder = ir.IRBuilder(request.append_basic_block("entry"))
        try:
            resumed, copied, original, environment, continuation = request.args
            source = self._entry_alloca(frame_type, "effect.pending")
            for index, value in (
                (COPIED, copied),
                (REQUEST, original),
                (ENVIRONMENT, environment),
                (CONTINUATION, continuation),
                (RESUMED, resumed),
            ):
                self._builder.store(value, self._cps_dispatch_field(source, index))
            size = self._builder.ptrtoint(
                self._builder.gep(ir.Constant(frame_type.as_pointer(), None), (ir.Constant(integer, 1),)),
                ir.IntType(64),
            )
            pending = self._builder.call(allocate, (self._builder.bitcast(source, pointer), size, retain, drop))
            outcome = self._builder.insert_value(ir.Constant(outcome_type, None), RESUMING, 0)
            self._builder.ret(self._builder.insert_value(outcome, pending, 2))
        finally:
            self._builder = saved_builder
        return request

    def _cps_request_resume(self, resumed, copied, *, request=None, environment=None, continuation=None):
        pointer = ir.IntType(8).as_pointer()
        null = ir.Constant(pointer, None)
        return self._builder.call(
            self._cps_resume_request,
            (
                resumed,
                copied,
                null if request is None else request,
                null if environment is None else environment,
                null if continuation is None else self._builder.bitcast(continuation, pointer),
            ),
        )

    def _emit_cps_dispatch_settle_pending(self, pending, outcome_type):
        """Drop what the pending resumes no longer need and return the new stack.

        Every resumed copy goes, newest first. A resume with no code after it
        goes whole, so its abandoned original is cleaned up now and later
        clones of the stack do not repeat it. Older entries were settled by an
        earlier suspension: the walk stops there and costs one visit per resume.
        """
        pointer = ir.IntType(8).as_pointer()
        null = ir.Constant(pointer, None)
        release = self._cps_clause_runtime()[1]
        function = self._builder.function
        head = self._entry_alloca(pointer, "effect.pending.head")
        link = self._entry_alloca(pointer.as_pointer(), "effect.pending.link")
        self._builder.store(pending, head)
        self._builder.store(head, link)
        check, visit, drop, unlink, keep, done = (
            function.append_basic_block(f"pending_{label}")
            for label in ("check", "visit", "drop", "unlink", "keep", "done")
        )
        self._builder.branch(check)
        self._builder.position_at_end(check)
        slot = self._builder.load(link)
        current = self._builder.load(slot)
        self._builder.cbranch(self._builder.icmp_unsigned("==", current, null), done, visit)
        self._builder.position_at_end(visit)
        frame = self._builder.bitcast(current, self._cps_dispatch_pending_type(outcome_type).as_pointer())
        copied_slot, next_slot = self._cps_dispatch_field(frame, COPIED), self._cps_dispatch_field(frame, NEXT)
        copied = self._builder.load(copied_slot)
        self._builder.cbranch(self._builder.icmp_unsigned("==", copied, null), done, drop)
        self._builder.position_at_end(drop)
        self._builder.store(null, copied_slot)
        self._builder.call(release, (copied,))
        continuation = self._builder.load(self._cps_dispatch_field(frame, CONTINUATION))
        self._builder.cbranch(self._builder.icmp_unsigned("==", continuation, null), unlink, keep)
        self._builder.position_at_end(unlink)
        self._builder.store(self._builder.load(next_slot), slot)
        self._builder.store(null, next_slot)
        self._builder.call(release, (current,))
        self._builder.branch(check)
        self._builder.position_at_end(keep)
        self._builder.store(next_slot, link)
        self._builder.branch(check)
        self._builder.position_at_end(done)
        return self._builder.load(head)

    def _emit_cps_dispatch_suspend(self, name, loop, layouts):
        """Emit the frame that leaves the handler with its whole pending stack.

        The frame repeats the operation and arguments of ``child`` for the
        outer handler. ``settled`` tells the loop whether the resumed child
        belongs to the clause body, whose operations skip this handler.
        """
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(32)
        flag = ir.IntType(1)
        zero = ir.Constant(integer, 0)
        outcome_type = loop.function_type.return_type
        suspend = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (pointer, pointer, pointer, pointer, flag, flag)),
            name=name,
        )
        suspend.linkage = "private"
        groups = {}
        for operation, (parameters, returned) in layouts.items():
            layout = (tuple(map(self._llvm_type, parameters)), self._result_payload_llvm_type(returned))
            groups.setdefault(layout, []).append(operation)
        saved_builder = self._builder
        self._builder = ir.IRBuilder(suspend.append_basic_block("entry"))
        try:
            child, operation, _, pending, _, _ = suspend.args
            pending = self._emit_cps_dispatch_settle_pending(pending, outcome_type)
            for position, (layout, operations) in enumerate(groups.items()):
                if len(groups) == 1:
                    self._builder.ret(
                        self._emit_cps_suspended_frame(f"{name}.{position}", suspend, pending, loop, *layout)
                    )
                    return suspend
                selected = suspend.append_basic_block("layout_selected")
                for effect, method in operations:
                    following = suspend.append_basic_block("operation_next")
                    expected = self._effect_operation_name(effect, method)
                    matches = self._builder.icmp_signed(
                        "==", self._builder.call(self._cps_dispatch_strcmp(), (operation, expected)), zero
                    )
                    self._builder.cbranch(matches, selected, following)
                    self._builder.position_at_end(following)
                self._builder.position_at_end(selected)
                self._builder.ret(self._emit_cps_suspended_frame(f"{name}.{position}", suspend, pending, loop, *layout))
                self._builder.position_at_end(following)
            self._emit_cps_dispatch_trap()
        finally:
            self._builder = saved_builder
        return suspend

    def _emit_cps_suspended_frame(self, name, suspend, pending, loop, argument_types, result_type):
        pointer = ir.IntType(8).as_pointer()
        outcome_type = loop.function_type.return_type
        child, operation, environment, _, settled, root = suspend.args
        prefix = self._builder.bitcast(child, ir.LiteralStructType((pointer, pointer, *argument_types)).as_pointer())
        arguments = [
            self._builder.load(self._cps_dispatch_field(prefix, 2 + index)) for index in range(len(argument_types))
        ]
        resume = ir.Function(self.module, ir.FunctionType(outcome_type, (pointer, result_type)), name=f"{name}.resume")
        resume.linkage = "private"
        child_index = 2 + len(arguments)
        pending_index, environment_index, settled_index, root_index = range(child_index + 1, child_index + 5)
        held = self._builder.call(self._cps_dispatch_hold(), (environment,))
        frame, frame_type = self._cps_clause_frame(
            (operation, self._builder.bitcast(resume, pointer), *arguments, child, pending, held, settled, root),
            (child_index, pending_index, environment_index),
            f"{name}.frame",
        )
        outcome = self._builder.insert_value(ir.Constant(outcome_type, None), SUSPENDED, 0)
        outcome = self._builder.insert_value(outcome, frame, 2)
        saved_builder = self._builder
        self._builder = ir.IRBuilder(resume.append_basic_block("entry"))
        try:
            fields = self._builder.bitcast(resume.args[0], frame_type.as_pointer())
            child_slot = self._cps_dispatch_field(fields, child_index)
            pending_slot = self._cps_dispatch_field(fields, pending_index)
            child = self._builder.load(child_slot)
            resumed = self._builder.call(
                self._cps_dispatch_callback(child, outcome_type, result_type), (child, resume.args[1])
            )
            finished = resume.append_basic_block("child_finished")
            ready = resume.append_basic_block("child_ready")
            self._builder.cbranch(
                self._builder.icmp_unsigned("==", self._builder.extract_value(resumed, 0), SUSPENDED), ready, finished
            )
            self._builder.position_at_end(finished)
            self._builder.store(ir.Constant(pointer, None), child_slot)
            self._builder.call(self._cps_clause_runtime()[1], (child,))
            self._builder.branch(ready)
            self._builder.position_at_end(ready)
            moved = self._builder.load(pending_slot)
            self._builder.store(ir.Constant(pointer, None), pending_slot)
            root = self._builder.load(self._cps_dispatch_field(fields, root_index))
            result = self._builder.call(
                loop,
                (
                    resumed,
                    self._builder.load(self._cps_dispatch_field(fields, environment_index)),
                    moved,
                    self._builder.load(self._cps_dispatch_field(fields, settled_index)),
                    root,
                ),
            )
            self._cps_transfer_cleanup_context(resume.args[0], result)
            self._builder.ret(self._cps_dispatch_boundary(result, root))
        finally:
            self._builder = saved_builder
        return outcome

    def _cps_dispatch_callback(self, frame, outcome_type, result_type):
        pointer = ir.IntType(8).as_pointer()
        prefix = self._builder.bitcast(frame, ir.LiteralStructType((pointer, pointer)).as_pointer())
        callback = self._builder.load(self._cps_dispatch_field(prefix, 1))
        return self._builder.bitcast(callback, ir.FunctionType(outcome_type, (pointer, result_type)).as_pointer())

    def _cps_dispatch_boundary(self, result, root):
        """An abort ends the whole handle, whose consumer sees a completed value."""
        tag = self._builder.extract_value(result, 0)
        aborted = self._builder.and_(root, self._builder.icmp_unsigned("==", tag, ABORTED))
        return self._builder.insert_value(result, self._builder.select(aborted, COMPLETED, tag), 0)

    def _cps_dispatch_strcmp(self):
        pointer = ir.IntType(8).as_pointer()
        return self.module.globals.get("strcmp") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(32), (pointer, pointer)), name="strcmp"
        )

    def _emit_cps_dispatch_trap(self):
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
