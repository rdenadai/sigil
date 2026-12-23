"""Resume a handler clause after an effectful call completes."""

from llvmlite import ir

from src.analyzer.types import NONE, OptionType

from src.parser.schema import ASTDeclaration, ASTNode, ASTType


class ClauseCallCPSCodegenMixin:
    def _cps_clause_normalize_nested_assignments(self, statement, position):
        statement = self._cps_clause_normalize_terminal_binding(statement)
        if statement.type == ASTType.CONDITIONAL_STATEMENT:
            arms = []
            for index, arm in enumerate(statement.children):
                body = [
                    lowered
                    for offset, child in enumerate(arm.children)
                    for lowered in self._cps_clause_normalize_nested_assignments(child, f"{position}.{index}.{offset}")
                ]
                arms.append(ASTNode(arm.type, arm.value, body, arm.token, dict(arm.metadata)))
            return [ASTNode(statement.type, statement.value, arms, statement.token, dict(statement.metadata))]
        if statement.type in {ASTType.FOR_STATEMENT, ASTType.LOOP_STATEMENT}:
            start = len(statement.value) + 1 if statement.type == ASTType.FOR_STATEMENT else 0
            body = [
                lowered
                for offset, child in enumerate(statement.children[start:])
                for lowered in self._cps_clause_normalize_nested_assignments(child, f"{position}.{offset}")
            ]
            return [
                ASTNode(
                    statement.type,
                    statement.value,
                    [*statement.children[:start], *body],
                    statement.token,
                    dict(statement.metadata),
                )
            ]
        return (
            self._cps_clause_normalize_bound_resume(statement, position)
            or self._cps_clause_normalize_assignment(statement, position)
            or self._cps_clause_bind_action_argument(statement, position)
            or [statement]
        )

    def _cps_clause_normalize_assignment(self, statement, position):
        if statement.type != ASTType.ASSIGNMENT_EXPRESSION or statement.children[0].type not in {
            ASTType.IDENTIFIER,
            ASTType.CLASS_MEMBER_ACCESS,
        }:
            return None
        value = statement.children[1]
        if self._handle_computation_is_pure(value) or not (
            value.type == ASTType.PERFORM_EXPRESSION
            or self._cps_effectful_call(value) is not None
            or self._cps_normalized_operands(value) is not None
        ):
            return None
        *target_steps, statement = self._cps_stage_assignment_target(statement, position)
        kind = self._node_semantic_type(value)
        name = f".sigil.effect.clause.assignment.{position}"
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [value], value.token)
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=value.token)
        self._synthetic_node_types[self._keep_synthetic_node(binding)] = kind
        self._synthetic_node_types[self._keep_synthetic_node(identifier)] = kind
        prefix = self._cps_normalize_block([binding], f"{position}.assignment")[0]
        assigned = ASTNode(
            statement.type,
            statement.value,
            [statement.children[0], identifier],
            statement.token,
            dict(statement.metadata),
        )
        return [*target_steps, *prefix, assigned]

    def _cps_clause_assignment_supported(self, statement, bound):
        return (
            statement.type == ASTType.ASSIGNMENT_EXPRESSION
            and (
                statement.children[0].type == ASTType.IDENTIFIER
                and statement.children[0].value in bound
                or statement.children[0].type == ASTType.CLASS_MEMBER_ACCESS
            )
            and self._cps_clause_assignable(
                self._node_semantic_type(statement.children[0]), self._node_semantic_type(statement.children[1])
            )
            and self._handle_computation_is_pure(statement.children[1])
        )

    def _cps_clause_assignable(self, target, value):
        """Report a value of the target's type, or one an option target wraps."""
        return target == value or isinstance(target, OptionType) and value in {target.inner, NONE}

    def _cps_clause_call_statement_supported(self, statement):
        return self._cps_clause_perform_statement_supported(statement) or (
            self._cps_supported_operation_result(self._node_semantic_type(statement))
            and self._handle_computation_is_pure(statement)
        )

    def _emit_cps_clause_call_stage(
        self,
        statement,
        remaining,
        runner,
        request,
        layouts,
        *,
        owns_request,
        handler_environment,
        managed_names,
        owned_names,
        discard=False,
        on_fallthrough=None,
        on_continue=None,
        on_break=None,
        loop_keys=None,
        precomputed_step=None,
    ):
        call = statement.children[0]
        step = precomputed_step if precomputed_step is not None else self._emit_expression(call)
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(32)
        zero = ir.Constant(integer, 0)
        outcome_type = runner.function_type.return_type
        kind = self._node_semantic_type(call)
        captures = [
            (name, self._builder.load(slot), type_)
            for name, slot in self._locals.items()
            if (type_ := self._local_semantic_types.get(name)) is not None
        ]
        shared_names = self._cps_shared_capture_names()
        hold = self.module.globals.get("sigil_effect_frame_hold") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_hold"
        )
        captured, managed = self._cps_clause_frame_captures(captures, managed_names, owned_names, 1)
        values = [
            request if owns_request else self._builder.call(hold, (request,)),
            *captured,
        ]
        handler_index = None
        if handler_environment is not None:
            handler_index = len(values)
            retain_environment = hold if getattr(self, "_cps_shared_handler", None) else self._cps_clause_runtime()[0]
            values.append(self._builder.call(retain_environment, (handler_environment,)))
        name = f".sigil.effect.clause.call.{len(self.module.globals)}"
        owned_indices = (0, handler_index) if handler_index is not None else (0,)
        environment, layout = self._cps_clause_frame(
            values, owned_indices, name, held_indices=(0,), managed_indices=managed, deep_copy_complex=True
        )
        pending_finally = getattr(self, "_cps_pending_clause_finally", None)
        if pending_finally is not None:
            cleanup, context = pending_finally
            action = ir.FunctionType(ir.VoidType(), (pointer,)).as_pointer()
            setter = self.module.globals.get("sigil_effect_frame_set_cleanup_context") or ir.Function(
                self.module,
                ir.FunctionType(ir.VoidType(), (pointer, action, pointer)),
                name="sigil_effect_frame_set_cleanup_context",
            )
            self._builder.call(setter, (environment, cleanup, context or ir.Constant(pointer, None)))
            self._cps_pending_clause_finally = None
        cleanup_frame = getattr(self, "_cps_cleanup_frame", None)
        if cleanup_frame is not None:
            transfer = self.module.globals.get("sigil_effect_frame_transfer_cleanup_context") or ir.Function(
                self.module,
                ir.FunctionType(ir.VoidType(), (pointer, pointer)),
                name="sigil_effect_frame_transfer_cleanup_context",
            )
            self._builder.call(transfer, (cleanup_frame, environment))
        continuation = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (pointer, self._result_payload_llvm_type(kind))),
            name=f"{name}.continue",
        )
        continuation.linkage = "private"
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        saved_shared_handler = getattr(self, "_cps_shared_handler", None)
        saved_cleanup_frame = getattr(self, "_cps_cleanup_frame", None)
        self._builder = ir.IRBuilder(continuation.append_basic_block("entry"))
        self._cps_cleanup_frame = continuation.args[0]
        self._locals, self._local_semantic_types = {}, {}
        try:
            frame = self._builder.bitcast(continuation.args[0], layout.as_pointer())
            restored_request = self._builder.load(self._builder.gep(frame, (zero, zero)))
            restored_handler = (
                self._builder.load(self._builder.gep(frame, (zero, ir.Constant(integer, handler_index))))
                if handler_index is not None
                else None
            )
            for index, (capture, _, type_) in enumerate(captures, start=1):
                self._locals[capture] = self._builder.gep(frame, (zero, ir.Constant(integer, index)))
                self._local_semantic_types[capture] = type_
            self._cps_rebind_shared_captures(restored_handler, shared_names)
            if loop_keys is not None:
                self._builder.store(restored_request, self._locals[loop_keys[0]])
                if restored_handler is not None:
                    self._builder.store(restored_handler, self._locals[loop_keys[1]])
            if not discard:
                destination = self._node_semantic_type(statement)
                if self._type_substitutions:
                    destination = self._substitute_type(destination, self._type_substitutions)
                value = continuation.args[1]
                if value.type != self._llvm_type(destination):
                    value = self._coerce_option_payload(value, destination, source_type=kind)
                slot = self._entry_alloca(value.type, statement.value.name)
                self._builder.store(value, slot)
                self._locals[statement.value.name] = slot
                self._local_semantic_types[statement.value.name] = destination
            owned = (
                frozenset({statement.value.name}) if not discard and self._cps_clause_owns(destination) else frozenset()
            )
            result = self._emit_cps_clause_stage(
                remaining,
                runner,
                restored_request,
                layouts,
                owns_request=False,
                # A new binding shadows the frame's borrowed capture of the same name.
                managed_names=frozenset(
                    name
                    for name, _, _ in captures
                    if name in managed_names | owned_names and (discard or name != statement.value.name)
                ),
                owned_names=owned,
                handler_environment=restored_handler,
                on_fallthrough=on_fallthrough,
                on_continue=on_continue,
                on_break=on_break,
                loop_keys=loop_keys,
            )
            if discard:
                self._cps_clause_release(continuation.args[1], kind)
            self._cps_transfer_cleanup_context(continuation.args[0], result)
            self._builder.ret(result)
        finally:
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._cps_shared_handler = saved_shared_handler
            self._cps_cleanup_frame = saved_cleanup_frame
        return self._emit_cps_clause_select(step, environment, continuation, layouts)
