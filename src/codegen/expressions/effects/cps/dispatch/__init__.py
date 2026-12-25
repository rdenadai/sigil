"""Drive a handler's resumes from one loop instead of the native stack.

A clause that resumes returns a resume request, and the loop pushes it on a
heap stack. Completed values pop the stack in LIFO order; an operation for an
outer handler moves the whole stack into the suspended frame.
"""

from llvmlite import ir

from .frames import (
    COMPLETED,
    CONTINUATION,
    CONTINUING,
    COPIED,
    ENVIRONMENT,
    NEXT,
    RESUMED,
    RESUMING,
    SUSPENDED,
    DispatchFrameCPSCodegenMixin,
)


class DispatchCPSCodegenMixin(DispatchFrameCPSCodegenMixin):
    def _emit_cps_dispatch_clauses(self, node, result_type, layout, captures):
        """Emit each clause as the action of its operation, or return None when one has an unsupported shape."""
        actions = []
        for clause in node.children[1:]:
            function = self._emit_cps_clause(clause, result_type, layout, captures)
            if function is None:
                return None
            effect = str(clause.metadata.get("resolved_effect", clause.value[0]))
            actions.append(((effect, str(clause.value[1])), function))
        return actions or None

    def _cps_dispatch_layouts(self, node, signature):
        effects = signature.effects | self._cps_clause_outward_effects(node.children[1:])
        # An operation of a clause leaves through the function that holds the `handle`.
        effects |= getattr(getattr(self, "_current_effect_signature", None), "effects", frozenset())
        return {
            (name, operation): layout
            for name in sorted(effects - {"Blocking"})
            for operation, layout in self._effect_symbol(name).operations.items()
        }

    def _emit_dispatched_handle(self, node, actions, step, signature, handler, *, propagates, shared):
        """Run ``step`` under the handler.

        ``handler`` holds its environment, layout and captures. The caller of a
        ``shared`` handler owns that environment. A handler that ``propagates``
        yields an outcome for its enclosing handler instead of a plain value.
        """
        environment, layout, captures = handler
        pointer = ir.IntType(8).as_pointer()
        flag = ir.IntType(1)
        outcome_type = step.type
        null = ir.Constant(pointer, None)
        name = f".sigil.effect.run.{len(self.module.globals)}"
        loop = ir.Function(
            self.module, ir.FunctionType(outcome_type, (outcome_type, pointer, pointer, flag, flag)), name=name
        )
        loop.linkage = "private"
        saved_builder = self._builder
        try:
            suspend = (
                self._emit_cps_dispatch_suspend(f"{name}.suspend", loop, self._cps_dispatch_layouts(node, signature))
                if propagates
                else None
            )
            self._emit_cps_dispatch_loop(loop, suspend, actions)
        finally:
            self._builder = saved_builder
        root = ir.Constant(flag, 1)
        result = self._builder.call(loop, (step, environment if captures else null, null, ir.Constant(flag, 0), root))
        if not shared:
            self._cps_release_handler_environment(environment, layout, captures)
        if not propagates:
            return self._builder.extract_value(result, 1)
        return self._cps_dispatch_boundary(result, root)

    def _emit_cps_dispatch_loop(self, loop, suspend, actions):
        pointer = ir.IntType(8).as_pointer()
        flag = ir.IntType(1)
        null = ir.Constant(pointer, None)
        outcome_type = loop.function_type.return_type
        pending_type = self._cps_dispatch_pending_type(outcome_type)
        release = self._cps_clause_runtime()[1]
        step, environment, initial, settled, root = loop.args
        self._builder = ir.IRBuilder(loop.append_basic_block("entry"))
        current_slot = self._entry_alloca(outcome_type, "effect.current")
        pending_slot = self._entry_alloca(pointer, "effect.pending")
        self._builder.store(step, current_slot)
        self._builder.store(initial, pending_slot)
        dispatch, settle, unwind, invalid = (
            loop.append_basic_block(label) for label in ("dispatch", "settle", "unwind", "invalid")
        )
        self._builder.cbranch(settled, settle, dispatch)

        def leave(request, operation, belongs_to_clause):
            if suspend is None:
                self._builder.branch(invalid)
                return
            self._builder.ret(
                self._builder.call(
                    suspend,
                    (
                        request,
                        operation,
                        environment,
                        self._builder.load(pending_slot),
                        ir.Constant(flag, belongs_to_clause),
                        root,
                    ),
                )
            )

        def operation_of(request):
            prefix = self._builder.bitcast(request, ir.LiteralStructType((pointer, pointer)).as_pointer())
            return self._builder.load(self._cps_dispatch_field(prefix, 0))

        self._builder.position_at_end(dispatch)
        current = self._builder.load(current_slot)
        active = loop.append_basic_block("active")
        self._builder.cbranch(
            self._builder.icmp_unsigned("==", self._builder.extract_value(current, 0), SUSPENDED), active, unwind
        )
        self._builder.position_at_end(active)
        request = self._builder.extract_value(current, 2)
        performed = operation_of(request)
        for (effect, method), action in actions:
            expected = self._effect_operation_name(effect, method)
            matched = loop.append_basic_block("clause")
            following = loop.append_basic_block("next_clause")
            self._builder.cbranch(
                self._builder.icmp_signed(
                    "==",
                    self._builder.call(self._cps_dispatch_strcmp(), (performed, expected)),
                    ir.Constant(ir.IntType(32), 0),
                ),
                matched,
                following,
            )
            self._builder.position_at_end(matched)
            self._builder.store(self._builder.call(action, (request, environment)), current_slot)
            self._builder.branch(settle)
            self._builder.position_at_end(following)
        leave(request, performed, 0)

        self._builder.position_at_end(settle)
        current = self._builder.load(current_slot)
        resuming = loop.append_basic_block("resuming")
        outward = loop.append_basic_block("outward")
        choice = self._builder.switch(self._builder.extract_value(current, 0), unwind)
        choice.add_case(RESUMING, resuming)
        choice.add_case(SUSPENDED, outward)
        continuing = loop.append_basic_block("continuing")
        choice.add_case(CONTINUING, continuing)
        self._builder.position_at_end(continuing)
        self._builder.store(self._builder.insert_value(current, SUSPENDED, 0), current_slot)
        self._builder.branch(dispatch)
        self._builder.position_at_end(resuming)
        pushed = self._builder.extract_value(current, 2)
        frame = self._builder.bitcast(pushed, pending_type.as_pointer())
        self._builder.store(self._builder.load(pending_slot), self._cps_dispatch_field(frame, NEXT))
        self._builder.store(pushed, pending_slot)
        self._builder.store(self._builder.load(self._cps_dispatch_field(frame, RESUMED)), current_slot)
        self._builder.branch(dispatch)
        self._builder.position_at_end(outward)
        request = self._builder.extract_value(current, 2)
        leave(request, operation_of(request), 1)

        self._builder.position_at_end(unwind)
        current = self._builder.load(current_slot)
        popped = self._builder.load(pending_slot)
        finished = loop.append_basic_block("finished")
        pop = loop.append_basic_block("pop")
        self._builder.cbranch(self._builder.icmp_unsigned("==", popped, null), finished, pop)
        self._builder.position_at_end(finished)
        self._builder.ret(current)
        self._builder.position_at_end(pop)
        frame = self._builder.bitcast(popped, pending_type.as_pointer())
        next_slot, copied_slot = self._cps_dispatch_field(frame, NEXT), self._cps_dispatch_field(frame, COPIED)
        self._builder.store(self._builder.load(next_slot), pending_slot)
        self._builder.store(null, next_slot)
        copied = self._builder.load(copied_slot)
        self._builder.store(null, copied_slot)
        self._builder.call(release, (copied,))
        continuation = self._builder.load(self._cps_dispatch_field(frame, CONTINUATION))
        proceed = loop.append_basic_block("continue")
        discard = loop.append_basic_block("discard")
        self._builder.cbranch(
            self._builder.and_(
                self._builder.icmp_unsigned("==", self._builder.extract_value(current, 0), COMPLETED),
                self._builder.icmp_unsigned("!=", continuation, null),
            ),
            proceed,
            discard,
        )
        self._builder.position_at_end(proceed)
        continuation_type = ir.FunctionType(outcome_type, (pointer, outcome_type.elements[1]))
        continued = self._builder.call(
            self._builder.bitcast(continuation, continuation_type.as_pointer()),
            (
                self._builder.load(self._cps_dispatch_field(frame, ENVIRONMENT)),
                self._builder.extract_value(current, 1),
            ),
        )
        self._builder.store(continued, current_slot)
        self._builder.call(release, (popped,))
        self._builder.branch(settle)
        self._builder.position_at_end(discard)
        self._builder.call(release, (popped,))
        self._builder.branch(unwind)
        self._builder.position_at_end(invalid)
        self._emit_cps_dispatch_trap()
