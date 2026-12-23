"""Run a handler clause's finally when its continuation is discarded."""

from llvmlite import ir

from src.analyzer.types import NONE, ResultType
from src.codegen.expressions.effects.cps.dispatch.frames import RESUMING, SUSPENDED
from src.codegen.expressions.effects.cps.flow.results import result_catch_parts
from src.parser.schema import ASTDeclaration, ASTNode, ASTType


class ClauseTryCPSCodegenMixin:
    _cps_resume_protected = False

    def _cps_clause_catch_branch_supported(self, clause, signature, caught):
        if not caught.children:
            return False
        branch = ASTNode(
            ASTType.HANDLER_CLAUSE, clause.value, list(caught.children), clause.token, dict(clause.metadata)
        )
        branch.metadata.pop("cps_clause_statements", None)
        return self._cps_clause_protected_supported(branch, signature, branch.children)

    def _cps_clause_result_catch_supported(self, clause, signature):
        protected = clause.children[0]
        parts = result_catch_parts(protected)
        if parts is None:
            return False
        try_index, binding, after, catches, _ = parts
        if (
            try_index == len(protected.value) - 1
            or not catches
            or any(not child.children for child in catches)
            or not isinstance(signature.returns, ResultType)
        ):
            return False
        prefix = protected.value[:try_index]
        if (
            binding.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            or not binding.children
            or binding.children[0].type != ASTType.TRY_EXPRESSION
            or any(
                not self._cps_clause_pure_binding(statement)
                and not self._cps_clause_perform_binding_supported(statement)
                and (
                    statement.type != ASTType.CALL_EXPRESSION
                    or self._node_semantic_type(statement) != NONE
                    or not self._handle_computation_is_pure(statement)
                )
                for statement in prefix
            )
        ):
            return False
        source = binding.children[0].children[0]
        source_type = self._node_semantic_type(source)
        branch = ASTNode(ASTType.HANDLER_CLAUSE, clause.value, list(after), clause.token, dict(clause.metadata))
        branch.metadata.pop("cps_clause_statements", None)
        branch.metadata["cps_bound_names"] = {
            binding.value.name,
            *(
                statement.value.name
                for statement in prefix
                if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            ),
        }
        return (
            isinstance(source_type, ResultType)
            and source_type.error == signature.returns.error
            and self._node_semantic_type(binding) == source_type.success
            and self._cps_clause_protected_supported(branch, signature, after)
            and (
                source.type == ASTType.IDENTIFIER
                or self._handle_computation_is_pure(source)
                or self._cps_clause_perform_statement_supported(source)
            )
            and all(self._handle_computation_is_pure(argument) for argument in source.children)
            and all(self._cps_clause_catch_branch_supported(clause, signature, caught) for caught in catches)
        )

    def _emit_cps_clause_result_catch(self, protected, suffix, runner, request, layouts, *, owns_request, **options):
        parts = result_catch_parts(protected)
        assert parts is not None
        try_index, binding, following, catches, _ = parts
        prefix = protected.value[:try_index]
        if any(self._cps_clause_perform_binding_supported(statement) for statement in prefix):
            pointer = ir.IntType(8).as_pointer()
            name = f".sigil.effect.clause.catch.prefix.{len(self.module.globals)}"
            request_key, environment_key = f"{name}.request", f"{name}.environment"
            for key, value in (
                (request_key, request),
                (environment_key, options.get("handler_environment") or ir.Constant(pointer, None)),
            ):
                slot = self._entry_alloca(pointer, key)
                self._builder.store(value, slot)
                self._locals[key] = slot
                self._local_semantic_types[key] = NONE

            def after_prefix(managed_names, owned_names, _owns_request):
                current_request = self._builder.load(self._locals[request_key])
                current_environment = self._builder.load(self._locals[environment_key])
                hold = self.module.globals.get("sigil_effect_frame_hold") or ir.Function(
                    self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_hold"
                )
                held = self._builder.call(hold, (current_request,))
                remaining = ASTNode(
                    ASTType.TRY_STATEMENT, protected.value[try_index:], protected.children, protected.token
                )
                return self._emit_cps_clause_result_catch(
                    remaining,
                    suffix,
                    runner,
                    held,
                    layouts,
                    owns_request=True,
                    **{
                        **options,
                        "managed_names": managed_names,
                        "owned_names": owned_names,
                        "handler_environment": current_environment
                        if options.get("handler_environment") is not None
                        else None,
                    },
                )

            result = self._emit_cps_clause_stage(
                prefix,
                runner,
                request,
                layouts,
                owns_request=False,
                **{**options, "on_fallthrough": after_prefix, "loop_keys": (request_key, environment_key)},
            )
            if owns_request:
                release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
                    self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
                )
                self._builder.call(release, (request,))
            return result
        owned = set(options.get("owned_names", frozenset()))
        for statement in protected.value[:try_index]:
            if self._cps_clause_pure_binding(statement):
                kind = self._emit_cps_clause_pure_binding(statement)
                if self._cps_clause_owns(kind):
                    owned.add(statement.value.name)
            else:
                self._emit_effect_discarded(statement)
        options = {**options, "owned_names": frozenset(owned)}
        source = binding.children[0].children[0]
        source_type = self._node_semantic_type(source)
        if source.type == ASTType.PERFORM_EXPRESSION or self._cps_effectful_call(source) is not None:
            name = f".sigil.effect.clause.catch.{len(self.module.globals)}"
            staged = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [source], source.token)
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=source.token)
            rewritten_try = ASTNode(ASTType.TRY_EXPRESSION, children=[identifier], token=binding.children[0].token)
            rewritten_binding = ASTNode(
                binding.type, binding.value, [rewritten_try], binding.token, dict(binding.metadata)
            )
            rewritten = ASTNode(
                ASTType.TRY_STATEMENT, [rewritten_binding, *following], protected.children, protected.token
            )
            self._synthetic_node_types[self._keep_synthetic_node(staged)] = source_type
            self._synthetic_node_types[self._keep_synthetic_node(identifier)] = source_type
            self._synthetic_node_types[self._keep_synthetic_node(rewritten_try)] = self._node_semantic_type(binding)
            self._synthetic_node_types[self._keep_synthetic_node(rewritten_binding)] = self._node_semantic_type(binding)
            return self._emit_cps_clause_stage(
                [staged, rewritten, *suffix], runner, request, layouts, owns_request=owns_request, **options
            )
        value = self._emit_expression(source, source_type)
        outcome_type = runner.function_type.return_type
        result_slot = self._entry_alloca(outcome_type, "clause.catch.result")
        success = self._builder.function.append_basic_block("clause_catch_success")
        failure = self._builder.function.append_basic_block("clause_catch_failure")
        merge = self._builder.function.append_basic_block("clause_catch_merge")
        self._builder.cbranch(
            self._builder.icmp_unsigned("==", self._builder.extract_value(value, 0), ir.Constant(ir.IntType(8), 1)),
            success,
            failure,
        )
        saved_locals, saved_types = self._locals, self._local_semantic_types
        self._builder.position_at_end(success)
        self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
        item = self._builder.extract_value(value, 1)
        local = self._entry_alloca(item.type, binding.value.name)
        self._builder.store(item, local)
        self._locals[binding.value.name] = local
        self._local_semantic_types[binding.value.name] = source_type.success
        owns_item = self._cps_clause_owns(source_type.success)
        if owns_item and self._effect_value_is_borrowed(source):
            self._builder.store(self._cps_clause_acquire(item, source_type.success), local)
        completed = self._emit_cps_clause_stage(
            [*following, *suffix],
            runner,
            request,
            layouts,
            owns_request=owns_request,
            **{
                **options,
                "owned_names": options.get("owned_names", frozenset())
                | ({binding.value.name} if owns_item else frozenset()),
            },
        )
        self._builder.store(completed, result_slot)
        self._builder.branch(merge)
        self._builder.position_at_end(failure)
        self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
        error = self._builder.extract_value(value, 2)
        for index, caught in enumerate(catches):
            matched = self._builder.function.append_basic_block(f"clause_catch_arm_{index}")
            skipped = self._builder.function.append_basic_block(f"clause_catch_next_{index}")
            self._builder.cbranch(self._emit_catch_pattern(caught.value, error, source_type.error), matched, skipped)
            self._builder.position_at_end(matched)
            self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
            snapshot = self._cleanup_snapshot()
            bound = frozenset(self._pattern_binding_names(self._catch_payload_pattern(caught.value)))
            if bound:
                self._emit_match_bindings(self._catch_payload_pattern(caught.value), error, source_type.error)
            if not self._effect_value_is_borrowed(source):
                self._release_managed(error, source_type.error)
            result = self._emit_cps_clause_stage(
                [*caught.children, *suffix],
                runner,
                request,
                layouts,
                owns_request=owns_request,
                **{**options, "owned_names": options.get("owned_names", frozenset()) | bound},
            )
            self._builder.store(result, result_slot)
            self._discard_tracked_since(snapshot)
            self._builder.branch(merge)
            self._builder.position_at_end(skipped)
        final_pattern = catches[-1].value
        while final_pattern is not None and final_pattern.type == ASTType.BINDING_PATTERN:
            final_pattern = final_pattern.children[0]
        if final_pattern is None or final_pattern.type == ASTType.WILDCARD_PATTERN:
            self._builder.unreachable()
        else:
            if self._effect_value_is_borrowed(source):
                self._retain_managed(error, source_type.error)
            for name in sorted(options.get("owned_names", frozenset())):
                self._cps_clause_release(self._builder.load(self._locals[name]), self._local_semantic_types[name])
            payload = ir.Constant(outcome_type.elements[1], None)
            payload = self._builder.insert_value(payload, error, 2)
            propagated = self._builder.insert_value(ir.Constant(outcome_type, None), payload, 1)
            if owns_request:
                release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
                    self.module,
                    ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)),
                    name="sigil_effect_frame_release",
                )
                self._builder.call(release, (request,))
            self._builder.store(propagated, result_slot)
            self._builder.branch(merge)
        self._locals, self._local_semantic_types = saved_locals, saved_types
        self._builder.position_at_end(merge)
        return self._builder.load(result_slot)

    def _cps_clause_protected_supported(self, clause, signature, statements):
        if len(statements) == 1 and statements[0].type == ASTType.ABORT_EXPRESSION:
            aborted = statements[0]
            return self._node_semantic_type(
                aborted.children[0]
            ) == signature.returns and self._handle_computation_is_pure(aborted.children[0])
        if len(statements) == 1 and statements[0].type == ASTType.RETURN_STATEMENT:
            returned = statements[0]
            if returned.children and returned.children[0].type == ASTType.RESUME_EXPRESSION:
                effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
                expected = effect.operations[clause.value[1]][1]
                return self._node_semantic_type(
                    returned.children[0].children[0]
                ) == expected and self._handle_computation_is_pure(returned.children[0].children[0])
            if returned.children:
                return self._node_semantic_type(
                    returned.children[0]
                ) == signature.returns and self._handle_computation_is_pure(returned.children[0])
        nested = ASTNode(ASTType.HANDLER_CLAUSE, clause.value, list(statements), clause.token, dict(clause.metadata))
        nested.metadata.pop("cps_clause_statements", None)
        if len(statements) == 1 and statements[0].type == ASTType.TRY_STATEMENT:
            return self._cps_clause_flow_supported(nested, signature)
        return super()._cps_clause_flow_supported(nested, signature)

    def _cps_clause_cleanup_context(self, statements, handler_environment=None):
        referenced = set(self._cps_referenced_locals(statements))
        captures = [
            (name, slot, self._local_semantic_types[name])
            for name, slot in self._locals.items()
            if name in referenced and name in self._local_semantic_types
        ]
        if not captures:
            return self._emit_runtime_cleanup_callback(statements), None
        pointer = ir.IntType(8).as_pointer()
        shared = getattr(self, "_cps_shared_handler", None) if handler_environment is not None else None
        shared_layout, shared_slots = shared if shared is not None else (None, {})
        shared_indices = {
            name: shared_slots[name][0]
            for name, slot, _ in captures
            if name in shared_slots and slot is shared_slots[name][1]
        }
        local_captures = [(name, slot, kind) for name, slot, kind in captures if name not in shared_indices]
        local_indices = {name: index for index, (name, _, _) in enumerate(local_captures, start=1)}
        if shared is None:
            context, layout = self._cps_handler_environment(captures)
        else:
            hold = self.module.globals.get("sigil_effect_frame_hold") or ir.Function(
                self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_effect_frame_hold"
            )
            values = [self._builder.call(hold, (handler_environment,))]
            managed = {}
            for index, (_, slot, kind) in enumerate(local_captures, start=1):
                value = self._builder.load(slot)
                if self._cps_clause_owns(kind):
                    value = self._cps_clause_acquire(value, kind)
                    managed[index] = kind
                values.append(value)
            name = f".sigil.effect.cleanup.shared.{len(self.module.globals)}"
            context, layout = self._cps_clause_frame(
                values, (0,), name, managed_indices=managed, deep_copy_complex=True
            )
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer,)),
            name=f".sigil.effect.clause.finally.{len(self.module.globals)}",
        )
        callback.linkage = "private"
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        try:
            frame = self._builder.bitcast(callback.args[0], layout.as_pointer())
            zero = ir.Constant(ir.IntType(32), 0)
            if shared is None:
                for index, (name, _, kind) in enumerate(captures):
                    self._locals[name] = self._builder.gep(frame, (zero, ir.Constant(ir.IntType(32), index)))
                    self._local_semantic_types[name] = kind
            else:
                parent = self._builder.load(self._builder.gep(frame, (zero, zero)))
                parent = self._builder.bitcast(parent, shared_layout.as_pointer())
                for name, _, kind in captures:
                    if name in shared_indices:
                        index = shared_indices[name]
                        self._locals[name] = self._builder.gep(parent, (zero, ir.Constant(ir.IntType(32), index)))
                    else:
                        index = local_indices[name]
                        self._locals[name] = self._builder.gep(frame, (zero, ir.Constant(ir.IntType(32), index)))
                    self._local_semantic_types[name] = kind
            self._emit_effect_cleanup(statements)
            self._builder.ret_void()
        finally:
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
        return callback, context

    def _cps_outcome_holds_frame(self, outcome):
        """Report whether an outcome is a suspended operation or a resume request."""
        tag = self._builder.extract_value(outcome, 0)
        return self._builder.or_(
            self._builder.icmp_unsigned("==", tag, SUSPENDED), self._builder.icmp_unsigned("==", tag, RESUMING)
        )

    def _cps_transfer_cleanup_context(self, source, result):
        pending = self._builder.function.append_basic_block("clause_cleanup_transfer")
        done = self._builder.function.append_basic_block("clause_cleanup_unchanged")
        merge = self._builder.function.append_basic_block("clause_cleanup_transfer_done")
        self._builder.cbranch(self._cps_outcome_holds_frame(result), pending, done)
        self._builder.position_at_end(pending)
        pointer = ir.IntType(8).as_pointer()
        transfer = self.module.globals.get("sigil_effect_frame_transfer_cleanup_context") or ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, pointer)),
            name="sigil_effect_frame_transfer_cleanup_context",
        )
        self._builder.call(transfer, (source, self._builder.extract_value(result, 2)))
        self._builder.branch(merge)
        self._builder.position_at_end(done)
        self._builder.branch(merge)
        self._builder.position_at_end(merge)

    def _cps_clause_pure_try(self, statement):
        if statement.type != ASTType.TRY_STATEMENT or len(statement.children) != 1:
            return False
        cleanup = statement.children[0]
        if cleanup.type != ASTType.FINALLY_CLAUSE:
            return False
        allowed = {
            ASTType.DESTRUCTURING_DECLARATION,
            ASTType.VARIABLE_DECLARATION,
            ASTType.CONSTANT_DECLARATION,
            ASTType.CALL_EXPRESSION,
        }
        return all(
            child.type in allowed and self._handle_computation_is_pure(child)
            for child in (*statement.value, *cleanup.children)
        )

    def _cps_clause_sequential_finally(self, statement):
        if (
            statement.type != ASTType.TRY_STATEMENT
            or len(statement.children) != 1
            or statement.children[0].type != ASTType.FINALLY_CLAUSE
            or not statement.value
        ):
            return False

        def direct_perform(child):
            return (
                child.type == ASTType.PERFORM_EXPRESSION
                and self._cps_clause_perform_statement_supported(child)
                or child.type == ASTType.CALL_EXPRESSION
                and self._cps_effectful_call(child) is not None
                or self._cps_clause_perform_binding_supported(child)
                and child.children[0].type == ASTType.PERFORM_EXPRESSION
            )

        position = next(
            (
                index
                for index, child in enumerate(statement.value)
                if self._cps_clause_perform_binding_supported(child) or direct_perform(child)
            ),
            None,
        )
        first_call = (
            position is not None
            and statement.value[position].type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and statement.value[position].children[0].type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}
        )
        return (
            position is not None
            and (direct_perform(statement.value[position]) or first_call)
            and all(
                self._cps_clause_simple_destructuring(child)
                or self._cps_clause_pure_binding(child)
                or direct_perform(child)
                or self._cps_clause_perform_binding_supported(child)
                or self._cps_clause_sequential_finally(child)
                or child.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}
                or child.type == ASTType.CALL_EXPRESSION
                and self._handle_computation_is_pure(child)
                for child in (*statement.value[:position], *statement.value[position + 1 :])
            )
            and self._cps_cleanup_statements_supported(
                statement.children[0].children,
                {
                    **(self._local_semantic_types or {}),
                    **{
                        str(child.value): self._node_semantic_type(child)
                        for child in self._nodes(statement.children[0].children)
                        if child.type == ASTType.IDENTIFIER
                    },
                },
            )
        )

    def _cps_clause_flow_supported(self, clause, signature):
        statements = self._cps_clause_statements(clause)
        for index, statement in enumerate(statements[:-1]):
            if self._cps_clause_sequential_finally(statement):
                nested = ASTNode(
                    ASTType.HANDLER_CLAUSE,
                    clause.value,
                    [
                        *statements[:index],
                        *(
                            self._cps_clause_discarded_perform_node(child)
                            if child.type == ASTType.CALL_EXPRESSION and self._cps_effectful_call(child) is not None
                            else child
                            for child in statement.value
                        ),
                        *statements[index + 1 :],
                    ],
                    clause.token,
                    dict(clause.metadata),
                )
                nested.metadata.pop("cps_clause_statements", None)
                if self._cps_clause_flow_supported(nested, signature):
                    return True
        if len(statements) != 1 or statements[0].type != ASTType.TRY_STATEMENT:
            if (
                len(statements) > 1
                and statements[-1].type == ASTType.TRY_STATEMENT
                and all(
                    self._cps_clause_pure_binding(statement)
                    or self._cps_clause_perform_binding_supported(statement)
                    or statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                    and statement.children
                    and statement.children[0].type == ASTType.RESUME_EXPRESSION
                    and self._cps_clause_binding_supported(
                        statement,
                        signature.returns,
                        self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0]))).operations[
                            clause.value[1]
                        ][1],
                    )
                    or statement.type == ASTType.LOOP_STATEMENT
                    and self._cps_clause_condition_loop_supported(statement, clause, set(self._locals or {}))
                    or statement.type == ASTType.FOR_STATEMENT
                    and self._cps_clause_loop_flow_supported(statement, clause, set(self._locals or {}))
                    or statement.type == ASTType.CALL_EXPRESSION
                    and self._handle_computation_is_pure(statement)
                    for statement in statements[:-1]
                )
            ):
                nested = ASTNode(
                    ASTType.HANDLER_CLAUSE, clause.value, [statements[-1]], clause.token, dict(clause.metadata)
                )
                nested.metadata.pop("cps_clause_statements", None)
                return self._cps_clause_flow_supported(nested, signature)
            return super()._cps_clause_flow_supported(clause, signature)
        protected = statements[0]
        catches = [child for child in protected.children if child.type == ASTType.CATCH_CLAUSE]
        finally_clauses = [child for child in protected.children if child.type == ASTType.FINALLY_CLAUSE]
        if (
            len(finally_clauses) > 1
            or any(child.type not in {ASTType.CATCH_CLAUSE, ASTType.FINALLY_CLAUSE} for child in protected.children)
            or finally_clauses
            and not self._cps_cleanup_statements_supported(
                finally_clauses[0].children,
                {
                    **(self._local_semantic_types or {}),
                    **{
                        str(child.value): self._node_semantic_type(child)
                        for child in self._nodes(finally_clauses[0].children)
                        if child.type == ASTType.IDENTIFIER
                    },
                },
            )
        ):
            return False
        if catches:
            if any(
                child.type in {ASTType.TRY_EXPRESSION, ASTType.TRY_STATEMENT} for child in self._nodes(protected.value)
            ):
                return self._cps_clause_result_catch_supported(clause, signature)
            return self._cps_clause_protected_supported(clause, signature, protected.value)
        if not finally_clauses or len(protected.children) != 1:
            return False
        return self._cps_clause_protected_supported(clause, signature, protected.value)

    def _emit_cps_clause_stage(self, statements, runner, request, layouts, *, owns_request, **options):
        while statements:
            statement = statements[0]
            if "cps_clause_finally_exit" in statement.metadata:
                cleanup, body = statement.metadata["cps_clause_finally_exit"]
                self._emit_effect_cleanup(body)
                pointer = ir.IntType(8).as_pointer()
                action = ir.FunctionType(ir.VoidType(), (pointer,)).as_pointer()
                discard = self.module.globals.get("sigil_effect_frame_discard_cleanup_context") or ir.Function(
                    self.module,
                    ir.FunctionType(ir.VoidType(), (pointer, action)),
                    name="sigil_effect_frame_discard_cleanup_context",
                )
                self._builder.call(discard, (self._cps_cleanup_frame, cleanup))
                return self._emit_cps_clause_stage(
                    statements[1:], runner, request, layouts, owns_request=owns_request, **options
                )
            if self._cps_clause_pure_binding(statement):
                if statement.value.name in self._locals or any(
                    "cps_conditional_scope_boundary" in item.metadata for item in statements[1:]
                ):
                    break
                kind = self._emit_cps_clause_pure_binding(statement)
                if self._cps_clause_owns(kind):
                    options["owned_names"] = options.get("owned_names", frozenset()) | {statement.value.name}
            elif statement.type == ASTType.CALL_EXPRESSION and self._handle_computation_is_pure(statement):
                self._emit_effect_discarded(statement)
            else:
                break
            statements = statements[1:]
        if (
            not statements
            or statements[0].type != ASTType.TRY_STATEMENT
            or self._cps_clause_native_match(statements[0])
        ):
            return super()._emit_cps_clause_stage(
                statements, runner, request, layouts, owns_request=owns_request, **options
            )
        protected = statements[0]
        if self._cps_clause_sequential_finally(protected) and any(
            child.type == ASTType.CALL_EXPRESSION and self._cps_effectful_call(child) is not None
            for child in protected.value
        ):
            protected = ASTNode(
                protected.type,
                [
                    self._cps_clause_discarded_perform_node(child)
                    if child.type == ASTType.CALL_EXPRESSION and self._cps_effectful_call(child) is not None
                    else child
                    for child in protected.value
                ],
                protected.children,
                protected.token,
                dict(protected.metadata),
            )
        if self._cps_clause_pure_try(protected):
            snapshot = self._cleanup_snapshot()
            saved_locals, saved_types = self._locals.copy(), self._local_semantic_types.copy()
            self._emit_try_statement(protected, self._builder.function.name)
            self._release_tracked_since(snapshot)
            self._discard_tracked_since(snapshot)
            self._locals, self._local_semantic_types = saved_locals, saved_types
            return self._emit_cps_clause_stage(
                statements[1:], runner, request, layouts, owns_request=owns_request, **options
            )
        if self._cps_clause_sequential_finally(protected) and (statements[1:] or options.get("on_fallthrough")):
            first_effect_index = next(
                index
                for index, child in enumerate(protected.value)
                if self._cps_clause_perform_binding_supported(child) or child.type == ASTType.PERFORM_EXPRESSION
            )
            if first_effect_index:
                remaining = ASTNode(
                    protected.type,
                    protected.value[first_effect_index:],
                    protected.children,
                    protected.token,
                    dict(protected.metadata),
                )
                return self._emit_cps_clause_stage(
                    [*protected.value[:first_effect_index], remaining, *statements[1:]],
                    runner,
                    request,
                    layouts,
                    owns_request=owns_request,
                    **options,
                )
            pointer = ir.IntType(8).as_pointer()
            action = ir.FunctionType(ir.VoidType(), (pointer,)).as_pointer()
            cleanup, context = self._cps_clause_cleanup_context(
                protected.children[0].children, options.get("handler_environment")
            )
            first_effect = next(
                child
                for child in protected.value
                if self._cps_clause_perform_binding_supported(child) or child.type == ASTType.PERFORM_EXPRESSION
            )
            first_call = first_effect.type in {
                ASTType.VARIABLE_DECLARATION,
                ASTType.CONSTANT_DECLARATION,
            } and first_effect.children[0].type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}
            boundary = ASTNode(ASTType.RETURN_STATEMENT, metadata={"cps_conditional_scope_boundary": True})
            exit_marker = ASTNode(
                ASTType.RETURN_STATEMENT,
                metadata={"cps_clause_finally_exit": (cleanup, protected.children[0].children)},
            )
            previous_finally = getattr(self, "_cps_pending_clause_finally", None)
            if first_call:
                self._cps_pending_clause_finally = (cleanup, context)
            try:
                body = [
                    item
                    for child in protected.value
                    for item in (
                        (boundary, exit_marker, child)
                        if child.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}
                        else (child,)
                    )
                ]
                result = self._emit_cps_clause_stage(
                    [*body, boundary, exit_marker, *statements[1:]],
                    runner,
                    request,
                    layouts,
                    owns_request=False,
                    **options,
                )
            finally:
                self._cps_pending_clause_finally = previous_finally
            setter = self.module.globals.get("sigil_effect_frame_set_cleanup_context") or ir.Function(
                self.module,
                ir.FunctionType(ir.VoidType(), (pointer, action, pointer)),
                name="sigil_effect_frame_set_cleanup_context",
            )
            if not first_call:
                self._builder.call(
                    setter, (self._builder.extract_value(result, 2), cleanup, context or ir.Constant(pointer, None))
                )
            if owns_request:
                release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
                    self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
                )
                self._builder.call(release, (request,))
            return result
        catches = any(child.type == ASTType.CATCH_CLAUSE for child in protected.children)
        finally_clause = next((child for child in protected.children if child.type == ASTType.FINALLY_CLAUSE), None)
        if finally_clause is None and catches:
            return (
                self._emit_cps_clause_result_catch(
                    protected, statements[1:], runner, request, layouts, owns_request=owns_request, **options
                )
                if any(child.type == ASTType.TRY_EXPRESSION for child in self._nodes(protected.value))
                else self._emit_cps_clause_stage(
                    [*protected.value, *statements[1:]], runner, request, layouts, owns_request=owns_request, **options
                )
            )
        cleanup_locals = dict(self._locals)
        cleanup_types = dict(self._local_semantic_types)
        cleanup, context = self._cps_clause_cleanup_context(finally_clause.children, options.get("handler_environment"))
        # A deferred resume carries the cleanup in its frame, so it needs a continuation to outlive a suspension.
        saved_protected, self._cps_resume_protected = self._cps_resume_protected, True
        if catches and any(child.type == ASTType.TRY_EXPRESSION for child in self._nodes(protected.value)):
            result = self._emit_cps_clause_result_catch(
                protected, statements[1:], runner, request, layouts, owns_request=False, **options
            )
        else:
            result = self._emit_cps_clause_stage(
                [*protected.value, *statements[1:]], runner, request, layouts, owns_request=False, **options
            )
        self._cps_resume_protected = saved_protected
        pointer = ir.IntType(8).as_pointer()
        action = ir.FunctionType(ir.VoidType(), (pointer,)).as_pointer()
        pending = self._builder.function.append_basic_block("clause_finally_pending")
        finished = self._builder.function.append_basic_block("clause_finally_finished")
        merge = self._builder.function.append_basic_block("clause_finally_merge")
        self._builder.cbranch(self._cps_outcome_holds_frame(result), pending, finished)
        self._builder.position_at_end(pending)
        setter = self.module.globals.get("sigil_effect_frame_set_cleanup_context") or ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, action, pointer)),
            name="sigil_effect_frame_set_cleanup_context",
        )
        self._builder.call(
            setter, (self._builder.extract_value(result, 2), cleanup, context or ir.Constant(pointer, None))
        )
        if owns_request:
            release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
            )
            self._builder.call(release, (request,))
        self._builder.branch(merge)
        self._builder.position_at_end(finished)
        previous_locals, previous_types = self._locals, self._local_semantic_types
        self._locals, self._local_semantic_types = cleanup_locals, cleanup_types
        try:
            self._emit_effect_cleanup(finally_clause.children)
        finally:
            self._locals, self._local_semantic_types = previous_locals, previous_types
        if context is not None:
            release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
            )
            self._builder.call(release, (context,))
        if owns_request:
            release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
            )
            self._builder.call(release, (request,))
        self._builder.branch(merge)
        self._builder.position_at_end(merge)
        return result
