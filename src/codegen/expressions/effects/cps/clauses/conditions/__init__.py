"""Preserve handler clause branches after an outer operation resumes."""

from src.analyzer.symbols import EffectSymbol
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
                or child.type == ASTType.MATCH_STATEMENT
                and any(
                    self._cps_clause_guard_performs(arm)
                    or self._cps_clause_perform_statement_supported(arm.children[-1])
                    for arm in child.children
                )
                for arm in statements[position].children
                for child in arm.children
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
                    [*arm.children, *remainder],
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
            if "cps_conditional_scope_boundary" in statement.metadata:
                return self._emit_cps_clause_stage(
                    statements[1:], runner, request, layouts, owns_request=owns_request, **options
                )
            if "cps_clause_match_tail" in statement.metadata:
                tail, names = statement.metadata["cps_clause_match_tail"]
                return self._cps_clause_call_match_tail(tail, names, request, owns_request, options)
            if "cps_match_scope_exit" in statement.metadata:
                names, aliases = statement.metadata["cps_match_scope_exit"]
                owned = options.get("owned_names", frozenset())
                managed = options.get("managed_names", frozenset())
                for name in names:
                    kind = self._local_semantic_types[name]
                    if name in owned and (self._cps_owned_value_type(kind) or self._type_ops_contains_complex(kind)):
                        self._release_typeops_value(self._builder.load(self._locals[name]), kind)
                    owned = owned - {name}
                    managed = managed - {name}
                    self._locals.pop(name)
                    self._local_semantic_types.pop(name)
                    if name in aliases:
                        alias = aliases[name]
                        self._locals[name] = self._locals.pop(alias)
                        self._local_semantic_types[name] = self._local_semantic_types.pop(alias)
                        if alias in owned:
                            owned = (owned - {alias}) | {name}
                        if alias in managed:
                            managed = (managed - {alias}) | {name}
                options["owned_names"], options["managed_names"] = owned, managed
                return self._emit_cps_clause_stage(
                    statements[1:], runner, request, layouts, owns_request=owns_request, **options
                )
            elif self._cps_clause_pure_binding(statement):
                if statement.value.name in self._locals or any(
                    "cps_conditional_scope_boundary" in item.metadata for item in statements[1:]
                ):
                    break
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
        if statements and statements[0].type == ASTType.MATCH_STATEMENT:
            return self._emit_cps_clause_stage(
                statements, runner, request, layouts, owns_request=owns_request, **options
            )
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
            boundary = ASTNode(ASTType.RETURN_STATEMENT, metadata={"cps_conditional_scope_boundary": True})
            result = self._emit_cps_clause_stage(
                [*arm.children, boundary, *statements[1:]],
                runner,
                request,
                layouts,
                owns_request=owns_request,
                **options,
            )
            self._builder.store(result, result_slot)
            self._builder.branch(merge)
        self._locals, self._local_semantic_types = saved_locals, saved_types
        self._builder.position_at_end(merge)
        return self._builder.load(result_slot)
