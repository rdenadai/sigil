"""Drive a handler's resumes from one loop instead of the native stack.

A clause that resumes returns a resume request, and the loop pushes it on a
heap stack. Completed values pop the stack in LIFO order; an operation for an
outer handler moves the whole stack into the suspended frame.
"""

from llvmlite import ir

from src.parser.schema import ASTNode, ASTType

from .frames import (
    COMPLETED,
    CONTINUATION,
    COPIED,
    ENVIRONMENT,
    NEXT,
    RESUMED,
    RESUMING,
    SUSPENDED,
    DispatchFrameCPSCodegenMixin,
)


class DispatchCPSCodegenMixin(DispatchFrameCPSCodegenMixin):
    def _cps_dispatch_terminal_clause(self, clause, signature):
        """Normalize a clause made of one terminal action, or return ``None``."""
        statements = self._cps_clause_statements(clause)
        if len(statements) != 1:
            return None
        terminal = statements[0]
        action = terminal.children[0] if terminal.type == ASTType.RETURN_STATEMENT and terminal.children else terminal
        if action.type == ASTType.RESUME_EXPRESSION:
            effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
            expression, expected = action.children[0], effect.operations[clause.value[1]][1]
            terminal = ASTNode(ASTType.RETURN_STATEMENT, children=[action], token=action.token)
        elif action.type == ASTType.ABORT_EXPRESSION:
            expression, expected, terminal = action.children[0], signature.returns, action
        elif terminal.type == ASTType.RETURN_STATEMENT and terminal.children:
            expression, expected = action, signature.returns
        else:
            return None
        if not self._cps_clause_value_supported(expression, expected):
            return None
        metadata = {**clause.metadata, "cps_clause_statements": [terminal]}
        return ASTNode(clause.type, clause.value, [terminal], clause.token, metadata)

    def _cps_dispatch_clauses(self, node, signature, *, forwards):
        """Return the clauses the loop can run, or ``None`` to keep native recursion."""
        clauses = []
        for clause in node.children[1:]:
            if not (forwards and self._cps_clause_forwards_perform(clause)) and not self._cps_clause_flow_supported(
                clause, signature
            ):
                clause = self._cps_dispatch_terminal_clause(clause, signature)
                if clause is None:
                    return None
            clauses.append(clause)
        return clauses or None

    def _cps_dispatch_layouts(self, node, signature):
        effects = set(signature.effects)
        for child in self._nodes(node.children[1:]):
            if child.type == ASTType.PERFORM_EXPRESSION:
                effects.add(str(child.metadata.get("resolved_effect", child.value[0])))
            elif child.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}:
                called = self._cps_effectful_call(child)
                if called is not None:
                    effects |= called.effects
        return {
            (name, operation): layout
            for name in sorted(effects - {"Blocking"})
            for operation, layout in self._effect_symbol(name).operations.items()
        }

    def _emit_dispatched_handle(self, node, step, signature, handler, *, forwards, propagates, shared):
        """Run ``step`` under the handler, or return ``None`` to keep native recursion.

        ``handler`` holds its environment, layout and captures. The caller of a
        ``shared`` handler owns that environment. A handler that ``propagates``
        yields an outcome for its enclosing handler instead of a plain value.
        """
        clauses = self._cps_dispatch_clauses(node, signature, forwards=forwards)
        if clauses is None:
            return None
        environment, layout, captures = handler
        pointer = ir.IntType(8).as_pointer()
        flag = ir.IntType(1)
        outcome_type = step.type
        null = ir.Constant(pointer, None)
        name = f".sigil.effect.run.{len(self.module.globals)}"
        loop = ir.Function(
            self.module, ir.FunctionType(outcome_type, (outcome_type, pointer, pointer, flag, flag)), name=name
        )
        # Protected and looping clause code still enters the handler natively.
        runner = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (outcome_type, pointer) if captures else (outcome_type,)),
            name=f"{name}.nested",
        )
        loop.linkage = runner.linkage = "private"
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        saved_shared = getattr(self, "_cps_shared_handler", None)
        saved_request = self._cps_resume_request
        try:
            self._builder = ir.IRBuilder(runner.append_basic_block("entry"))
            self._builder.ret(
                self._builder.call(
                    loop,
                    (
                        runner.args[0],
                        runner.args[1] if captures else null,
                        null,
                        ir.Constant(flag, 0),
                        ir.Constant(flag, 0),
                    ),
                )
            )
            suspend = (
                self._emit_cps_dispatch_suspend(f"{name}.suspend", loop, self._cps_dispatch_layouts(node, signature))
                if propagates
                else None
            )
            self._cps_resume_request = self._emit_cps_resume_request(f"{name}.resume", outcome_type)
            actions = []
            for index, clause in enumerate(clauses):
                operation = (str(clause.metadata.get("resolved_effect", clause.value[0])), str(clause.value[1]))
                if forwards and self._cps_clause_forwards_perform(clause):
                    performed = clause.children[0].children[0]
                    action = (
                        str(performed.metadata.get("resolved_effect", performed.value[0])),
                        str(performed.value[1]),
                    )
                else:
                    action = self._emit_cps_dispatch_clause(
                        f"{name}.clause.{index}", clause, runner, signature, layout, captures
                    )
                actions.append((operation, action))
            self._emit_cps_dispatch_loop(loop, suspend, actions)
        finally:
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._cps_shared_handler, self._cps_resume_request = saved_shared, saved_request
        root = ir.Constant(flag, 1)
        result = self._builder.call(loop, (step, environment if captures else null, null, ir.Constant(flag, 0), root))
        if not shared:
            self._cps_release_handler_environment(environment, layout, captures)
        if not propagates:
            return self._builder.extract_value(result, 1)
        return self._cps_dispatch_boundary(result, root)

    def _emit_cps_dispatch_clause(self, name, clause, runner, signature, layout, captures):
        pointer = ir.IntType(8).as_pointer()
        function = ir.Function(
            self.module, ir.FunctionType(runner.function_type.return_type, (pointer, pointer)), name=name
        )
        function.linkage = "private"
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        self._cps_restore_handler_captures(function, layout, captures)
        self._cps_shared_handler = (
            (layout, {name: (index, self._locals[name]) for index, (name, _, _) in enumerate(captures)})
            if captures
            else None
        )
        self._builder.ret(
            self._emit_cps_clause_flow(
                clause, runner, function.args[0], signature, function.args[1] if captures else None
            )
        )
        return function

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
            if isinstance(action, tuple):
                leave(request, self._effect_operation_name(*action), 0)
            else:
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
