"""Preserve handler clause branches after an outer operation resumes."""

from llvmlite import ir

from src.analyzer.symbols import EffectSymbol
from src.analyzer.types import NONE
from src.parser.schema import ASTNode, ASTType


class ClauseConditionCPSCodegenMixin:
    def _cps_clause_branch_flow_supported(self, clause, statements, signature, operation_type, bound):
        if len(statements) == 1 and statements[0].type == ASTType.RETURN_STATEMENT and statements[0].children:
            action = statements[0].children[0]
            if self._cps_clause_return_perform_supported(statements[0], signature.returns):
                return True
            if action.type == ASTType.RESUME_EXPRESSION:
                return self._node_semantic_type(
                    action.children[0]
                ) == operation_type and self._handle_computation_is_pure(action.children[0])
            return self._node_semantic_type(action) == signature.returns and self._handle_computation_is_pure(action)
        branch = ASTNode(ASTType.HANDLER_CLAUSE, clause.value, list(statements), clause.token, dict(clause.metadata))
        branch.metadata.pop("cps_clause_statements", None)
        branch.metadata["cps_bound_names"] = bound
        return self._cps_clause_flow_supported(branch, signature)

    def _cps_clause_flow_supported(self, clause, signature):
        statements = self._cps_clause_statements(clause)
        position = next(
            (i for i, statement in enumerate(statements) if statement.type == ASTType.CONDITIONAL_STATEMENT), None
        )
        if (
            position is None
            or not any(self._cps_clause_perform_binding_supported(statement) for statement in statements[:position])
            and not any(
                self._cps_clause_pure_binding(statement)
                and self._cps_owned_value_type(self._node_semantic_type(statement))
                for statement in statements[:position]
            )
            and not any(
                self._cps_clause_perform_binding_supported(child)
                or self._cps_clause_return_perform_supported(child, signature.returns)
                for arm in statements[position].children
                for child in self._nodes(arm.children)
            )
        ):
            return super()._cps_clause_flow_supported(clause, signature)
        for name in signature.effects - {"Blocking"}:
            effect = self._effect_symbol(name)
            if not isinstance(effect, EffectSymbol) or any(
                not self._cps_supported_operation_result(returned)
                or any(not self._cps_supported_operation_result(parameter) for parameter in parameters)
                for parameters, returned in effect.operations.values()
            ):
                return False
        prefix = all(
            self._cps_clause_perform_binding_supported(statement)
            or self._cps_clause_pure_binding(statement)
            or statement.type == ASTType.CALL_EXPRESSION
            and self._handle_computation_is_pure(statement)
            for statement in statements[:position]
        )
        effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
        operation_type = effect.operations[clause.value[1]][1]
        if not prefix:
            return False
        conditional = statements[position]
        remainder = statements[position + 1 :]
        if self._cps_clause_conditional_supported(conditional, signature.returns, operation_type, remainder):
            return True
        arms = self._cps_clause_conditional_arms(conditional, remainder)
        return (
            arms is not None
            and self._handle_computation_is_pure(arms[0].value)
            and all(
                self._cps_clause_branch_flow_supported(
                    clause,
                    [
                        *arm.children,
                        *(
                            ()
                            if arm.children
                            and arm.children[-1].type in {ASTType.RETURN_STATEMENT, ASTType.ABORT_EXPRESSION}
                            else remainder
                        ),
                    ],
                    signature,
                    operation_type,
                    {
                        statement.value.name
                        for statement in statements[:position]
                        if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                    },
                )
                for arm in arms
            )
        )

    def _emit_cps_clause_stage(self, statements, runner, request, layouts, *, owns_request, **options):
        while statements:
            statement = statements[0]
            if self._cps_clause_pure_binding(statement):
                kind = self._emit_cps_clause_pure_binding(statement)
                if self._cps_owned_value_type(kind):
                    options["owned_names"] = options.get("owned_names", frozenset()) | {statement.value.name}
            elif self._cps_clause_scalar_assignment(statement):
                self._emit_assignment(statement)
            elif statement.type == ASTType.CALL_EXPRESSION and self._handle_computation_is_pure(statement):
                value = self._emit_expression(statement)
                self._release_managed(value, self._node_semantic_type(statement))
            else:
                break
            statements = statements[1:]
        if not statements or statements[0].type != ASTType.CONDITIONAL_STATEMENT:
            return super()._emit_cps_clause_stage(
                statements, runner, request, layouts, owns_request=owns_request, **options
            )
        arms = self._cps_conditional_arms(statements[0])
        if all(
            self._cps_clause_scalar_assignment(child)
            or child.type == ASTType.CALL_EXPRESSION
            and self._handle_computation_is_pure(child)
            for arm in arms
            for child in arm.children
        ):
            taken = self._builder.function.append_basic_block("clause_condition_taken")
            skipped = self._builder.function.append_basic_block("clause_condition_skipped")
            merge = self._builder.function.append_basic_block("clause_condition_merge")
            self._builder.cbranch(self._emit_expression(arms[0].value), taken, skipped)
            for arm, block in zip(arms, (taken, skipped), strict=True):
                self._builder.position_at_end(block)
                for child in arm.children:
                    if child.type == ASTType.ASSIGNMENT_EXPRESSION:
                        self._emit_assignment(child)
                    else:
                        value = self._emit_expression(child)
                        self._release_managed(value, self._node_semantic_type(child))
                self._builder.branch(merge)
            self._builder.position_at_end(merge)
            return self._emit_cps_clause_stage(
                statements[1:], runner, request, layouts, owns_request=owns_request, **options
            )
        # An arm can hide a capture that the suffix or an enclosing loop still needs.
        shadowed = any(
            child.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and child.value.name in self._locals
            for arm in arms
            for child in self._nodes(arm.children)
        )
        exits = any(options.get(key) is not None for key in ("on_fallthrough", "on_continue", "on_break"))
        if shadowed and (statements[1:] or exits):
            return self._emit_cps_clause_shadowed_condition(
                statements, arms, runner, request, layouts, owns_request, options
            )
        if not owns_request and options.get("loop_keys") is not None and statements[1:] and not shadowed:
            return self._emit_cps_clause_condition_join(statements, arms, runner, request, layouts, options)
        outcome = runner.function_type.return_type
        result_slot = self._entry_alloca(outcome, "clause.condition.result")
        taken = self._builder.function.append_basic_block("clause_condition_taken")
        skipped = self._builder.function.append_basic_block("clause_condition_skipped")
        merge = self._builder.function.append_basic_block("clause_condition_merge")
        self._builder.cbranch(self._emit_expression(arms[0].value), taken, skipped)
        saved_locals, saved_types = self._locals, self._local_semantic_types
        for arm, block in zip(arms, (taken, skipped), strict=True):
            self._builder.position_at_end(block)
            self._locals = dict(saved_locals)
            self._local_semantic_types = dict(saved_types)
            result = self._emit_cps_clause_stage(
                [*arm.children, *statements[1:]], runner, request, layouts, owns_request=owns_request, **options
            )
            self._builder.store(result, result_slot)
            self._builder.branch(merge)
        self._locals, self._local_semantic_types = saved_locals, saved_types
        self._builder.position_at_end(merge)
        return self._builder.load(result_slot)

    def _emit_cps_clause_shadowed_condition(self, statements, arms, runner, request, layouts, owns_request, options):
        pointer = ir.IntType(8).as_pointer()
        saved_locals, saved_types = self._locals, self._local_semantic_types
        self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
        shadowed = {
            child.value.name
            for arm in arms
            for child in self._nodes(arm.children)
            if child.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and child.value.name in saved_locals
        }
        prefix = f".sigil.effect.clause.scope.{len(self.module.globals)}"
        aliases = {name: f"{prefix}.{index}" for index, name in enumerate(sorted(shadowed))}
        restored_names = {alias: name for name, alias in aliases.items()}
        saved_shared = getattr(self, "_cps_shared_handler", None)
        shared_names = self._cps_shared_capture_names()
        self._cps_alias_shared_captures({name: alias for name, alias in aliases.items() if name in shared_names})
        managed = options.get("managed_names", frozenset()) | options.get("owned_names", frozenset())
        for name, alias in aliases.items():
            self._locals[alias] = self._locals[name]
            self._local_semantic_types[alias] = self._local_semantic_types[name]
            if name in managed:
                managed = (managed - {name}) | {alias}
        keys = options.get("loop_keys")
        if keys is None:
            keys = (f"{prefix}.request", f"{prefix}.environment")
            for key, value in zip(keys, (request, options.get("handler_environment")), strict=True):
                slot = self._entry_alloca(pointer, key)
                self._builder.store(value if value is not None else ir.Constant(pointer, None), slot)
                self._locals[key] = slot
                self._local_semantic_types[key] = NONE
        scoped_locals, scoped_types = self._locals, self._local_semantic_types

        def scoped_exit(callback):
            if callback is None:
                return None

            def exit_branch(current_managed, current_owned):
                current_locals, current_types = self._locals, self._local_semantic_types
                current_shared = getattr(self, "_cps_shared_handler", None)
                self._cps_alias_shared_captures(restored_names)
                for name in current_owned:
                    self._release_managed(self._builder.load(current_locals[name]), current_types[name])
                self._locals = {name: current_locals[aliases.get(name, name)] for name in saved_locals}
                self._local_semantic_types = {name: current_types[aliases.get(name, name)] for name in saved_locals}
                for key in keys:
                    self._locals[key] = current_locals[key]
                    self._local_semantic_types[key] = current_types[key]
                restored = frozenset(name for name in saved_locals if aliases.get(name, name) in current_managed)
                try:
                    return callback(restored, frozenset())
                finally:
                    self._locals, self._local_semantic_types = current_locals, current_types
                    self._cps_shared_handler = current_shared

            return exit_branch

        def fallthrough(current_managed, current_owned):
            current_locals, current_types = self._locals, self._local_semantic_types
            current_shared = getattr(self, "_cps_shared_handler", None)
            self._cps_alias_shared_captures(restored_names)
            for name in current_owned:
                self._release_managed(self._builder.load(current_locals[name]), current_types[name])
            self._locals = {name: current_locals[aliases.get(name, name)] for name in saved_locals}
            self._local_semantic_types = {name: current_types[aliases.get(name, name)] for name in saved_locals}
            for key in keys:
                self._locals[key] = current_locals[key]
                self._local_semantic_types[key] = current_types[key]
            restored_managed = frozenset(name for name in saved_locals if aliases.get(name, name) in current_managed)
            try:
                return self._emit_cps_clause_stage(
                    statements[1:],
                    runner,
                    self._builder.load(current_locals[keys[0]]),
                    layouts,
                    owns_request=False,
                    **{
                        **options,
                        "handler_environment": (
                            self._builder.load(current_locals[keys[1]])
                            if options.get("handler_environment") is not None
                            else None
                        ),
                        "managed_names": restored_managed,
                        "owned_names": frozenset(),
                        "loop_keys": keys,
                    },
                )
            finally:
                self._locals, self._local_semantic_types = current_locals, current_types
                self._cps_shared_handler = current_shared

        outcome = runner.function_type.return_type
        result_slot = self._entry_alloca(outcome, "clause.scope.result")
        taken = self._builder.function.append_basic_block("clause_scope_taken")
        skipped = self._builder.function.append_basic_block("clause_scope_skipped")
        merge = self._builder.function.append_basic_block("clause_scope_merge")
        self._builder.cbranch(self._emit_expression(arms[0].value), taken, skipped)
        for arm, block in zip(arms, (taken, skipped), strict=True):
            self._builder.position_at_end(block)
            self._locals, self._local_semantic_types = dict(scoped_locals), dict(scoped_types)
            result = self._emit_cps_clause_stage(
                arm.children,
                runner,
                request,
                layouts,
                owns_request=False,
                **{
                    **options,
                    "managed_names": managed,
                    "owned_names": frozenset(),
                    "loop_keys": keys,
                    "on_fallthrough": fallthrough,
                    "on_continue": scoped_exit(options.get("on_continue")),
                    "on_break": scoped_exit(options.get("on_break")),
                },
            )
            self._builder.store(result, result_slot)
            self._builder.branch(merge)
        self._locals, self._local_semantic_types = saved_locals, saved_types
        self._cps_shared_handler = saved_shared
        self._builder.position_at_end(merge)
        for name in options.get("owned_names", frozenset()):
            self._release_managed(self._builder.load(self._locals[name]), self._local_semantic_types[name])
        if owns_request:
            self._builder.call(self._cps_clause_runtime()[1], (request,))
        return self._builder.load(result_slot)

    def _emit_cps_clause_condition_join(self, statements, arms, runner, request, layouts, options):
        pointer = ir.IntType(8).as_pointer()
        captures = [(name, slot.type.pointee, self._local_semantic_types[name]) for name, slot in self._locals.items()]
        shared_names = self._cps_shared_capture_names()
        environment = options.get("handler_environment")
        # The join borrows captures; its caller releases any values it owns after the call.
        managed = options.get("managed_names", frozenset()) | options.get("owned_names", frozenset())
        function = ir.Function(
            self.module,
            ir.FunctionType(runner.function_type.return_type, (pointer, pointer, *(kind for _, kind, _ in captures))),
            name=f".sigil.effect.clause.join.{len(self.module.globals)}",
        )
        function.linkage = "private"
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        saved_shared = getattr(self, "_cps_shared_handler", None)
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        try:
            for index, (name, _, semantic_type) in enumerate(captures, start=2):
                slot = self._entry_alloca(function.args[index].type, name)
                self._builder.store(function.args[index], slot)
                self._locals[name] = slot
                self._local_semantic_types[name] = semantic_type
            restored_handler = function.args[1] if environment is not None else None
            self._cps_rebind_shared_captures(restored_handler, shared_names)
            request_key, environment_key = options["loop_keys"]
            self._builder.store(function.args[0], self._locals[request_key])
            self._builder.store(function.args[1], self._locals[environment_key])
            result = self._emit_cps_clause_stage(
                statements[1:],
                runner,
                function.args[0],
                layouts,
                owns_request=False,
                **{
                    **options,
                    "handler_environment": restored_handler,
                    "managed_names": managed,
                    "owned_names": frozenset(),
                },
            )
            self._builder.ret(result)
        finally:
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._cps_shared_handler = saved_shared

        def join(current_managed, current_owned):
            request_key, environment_key = options["loop_keys"]
            result = self._builder.call(
                function,
                (
                    self._builder.load(self._locals[request_key]),
                    self._builder.load(self._locals[environment_key]),
                    *(self._builder.load(self._locals[name]) for name, _, _ in captures),
                ),
            )
            for name in current_owned:
                self._release_managed(self._builder.load(self._locals[name]), self._local_semantic_types[name])
            return result

        outcome = runner.function_type.return_type
        result_slot = self._entry_alloca(outcome, "clause.condition.result")
        taken = self._builder.function.append_basic_block("clause_condition_taken")
        skipped = self._builder.function.append_basic_block("clause_condition_skipped")
        merge = self._builder.function.append_basic_block("clause_condition_merge")
        self._builder.cbranch(self._emit_expression(arms[0].value), taken, skipped)
        for arm, block in zip(arms, (taken, skipped), strict=True):
            self._builder.position_at_end(block)
            self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
            result = self._emit_cps_clause_stage(
                arm.children,
                runner,
                request,
                layouts,
                owns_request=False,
                **{**options, "on_fallthrough": join},
            )
            self._builder.store(result, result_slot)
            self._builder.branch(merge)
        self._locals, self._local_semantic_types = saved_locals, saved_types
        self._builder.position_at_end(merge)
        return self._builder.load(result_slot)
