"""Preserve handler clause match arms after an outer operation resumes."""

from src.analyzer.symbols import EffectSymbol
from src.analyzer.types import BOOL, NONE, STRING
from src.lexer.token import TokenOperator
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

LITERAL_PATTERNS = {
    ASTType.INTEGER_LITERAL,
    ASTType.BOOLEAN_LITERAL,
    ASTType.STRING_LITERAL,
    ASTType.WILDCARD_PATTERN,
}


class ClauseMatchCPSCodegenMixin:
    def _cps_clause_guard_performs(self, arm):
        return (
            len(arm.children) == 3
            and arm.children[1].type == ASTType.PERFORM_EXPRESSION
            and self._node_semantic_type(arm.children[1]) == BOOL
            and all(self._handle_computation_is_pure(argument) for argument in arm.children[1].children)
        )

    def _cps_clause_lower_matches(self, statements):
        """Turn literal matches into branches, so both share one lowering.

        A guard that performs keeps its match: the subject must outlive the
        suspension.
        """
        lowered = []
        for statement in statements:
            if statement.type == ASTType.CONDITIONAL_STATEMENT:
                arms = [
                    ASTNode(arm.type, arm.value, self._cps_clause_lower_matches(arm.children), arm.token, arm.metadata)
                    for arm in statement.children
                ]
                statement = ASTNode(statement.type, statement.value, arms, statement.token, statement.metadata)
            returned = self._cps_clause_return_match(statement)
            matched = statement.children[0] if returned else statement
            if matched.type not in {ASTType.MATCH_STATEMENT, ASTType.MATCH_EXPRESSION} or not all(
                arm.children[0].type in LITERAL_PATTERNS
                and (len(arm.children) == 2 or self._handle_computation_is_pure(arm.children[1]))
                for arm in matched.children
            ):
                lowered.append(statement)
                continue
            subject = matched.value
            if subject.type != ASTType.IDENTIFIER:
                kind = self._node_semantic_type(subject)
                name = f".sigil.effect.clause.subject.{len(self._synthetic_node_types)}"
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [subject], subject.token)
                subject = ASTNode(ASTType.IDENTIFIER, name, token=subject.token)
                self._synthetic_node_types[id(binding)] = self._synthetic_node_types[id(subject)] = kind
                self._analysis["node_types"][id(subject)] = kind
                lowered.append(binding)
            lowered.extend(self._cps_clause_match_branches(subject, matched.children, returned))
        return lowered

    def _cps_clause_match_branches(self, subject, arms, returned):
        pattern, action = arms[0].children[0], arms[0].children[-1]
        guard = arms[0].children[1] if len(arms[0].children) == 3 else None
        if returned and action.type != ASTType.ABORT_EXPRESSION:
            action = ASTNode(ASTType.RETURN_STATEMENT, children=[action], token=action.token)
        if pattern.type == ASTType.WILDCARD_PATTERN:
            if guard is None:
                return [action]
            condition = guard
        else:
            self._synthetic_node_types[id(pattern)] = self._node_semantic_type(subject)
            equality = ASTNode(ASTType.LOGICAL_EXPRESSION, TokenOperator.EQUAL_EQUAL, [subject, pattern], pattern.token)
            condition = self._cps_clause_boolean(equality)
            if guard is not None:
                # The logical operators evaluate both sides; a guard runs only after its pattern matched.
                missed = self._cps_clause_boolean(ASTNode(ASTType.BOOLEAN_LITERAL, False, token=guard.token))
                condition = self._cps_clause_boolean(
                    ASTNode(ASTType.TERNARY_EXPRESSION, children=[condition, guard, missed], token=guard.token)
                )
        later = self._cps_clause_match_branches(subject, arms[1:], returned)
        taken = ASTNode(ASTType.IF_STATEMENT, condition, [action], arms[0].token)
        skipped = ASTNode(ASTType.ELSE_STATEMENT, children=later)
        return [ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[taken, skipped], token=arms[0].token)]

    def _cps_clause_boolean(self, node):
        self._synthetic_node_types[id(node)] = self._analysis["node_types"][id(node)] = BOOL
        return node

    def _cps_clause_flow_supported(self, clause, signature):
        statements = self._cps_clause_statements(clause)
        position = next(
            (i for i, statement in enumerate(statements) if statement.type == ASTType.MATCH_STATEMENT), None
        )
        if (
            position is None
            or not any(self._cps_clause_perform_binding_supported(statement) for statement in statements[:position])
            and not any(arm.children[-1].type == ASTType.PERFORM_EXPRESSION for arm in statements[position].children)
            and not any(self._cps_clause_guard_performs(arm) for arm in statements[position].children)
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
        if not all(
            self._cps_clause_perform_binding_supported(statement)
            or self._cps_clause_pure_binding(statement)
            or statement.type == ASTType.CALL_EXPRESSION
            and self._node_semantic_type(statement) == NONE
            and self._handle_computation_is_pure(statement)
            for statement in statements[:position]
        ):
            return False
        matched = statements[position]
        if (
            self._node_semantic_type(matched.value) != STRING
            and not self._cps_scalar_type(self._node_semantic_type(matched.value))
            or not self._handle_computation_is_pure(matched.value)
        ):
            return False
        handled = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
        operation_type = handled.operations[clause.value[1]][1]
        return all(
            arm.children[0].type
            in {ASTType.INTEGER_LITERAL, ASTType.BOOLEAN_LITERAL, ASTType.STRING_LITERAL, ASTType.WILDCARD_PATTERN}
            and (
                len(arm.children) == 2
                or self._node_semantic_type(arm.children[1]) == BOOL
                and (self._handle_computation_is_pure(arm.children[1]) or self._cps_clause_guard_performs(arm))
            )
            and (
                self._cps_clause_perform_statement_supported(arm.children[-1])
                or arm.children[-1].type == ASTType.RESUME_EXPRESSION
                and self._cps_clause_value_supported(arm.children[-1].children[0], operation_type)
                or arm.children[-1].type == ASTType.ABORT_EXPRESSION
                and self._node_semantic_type(arm.children[-1].children[0]) == signature.returns
                and self._handle_computation_is_pure(arm.children[-1].children[0])
                or arm.children[-1].type == ASTType.CALL_EXPRESSION
                and self._cps_supported_operation_result(self._node_semantic_type(arm.children[-1]))
                and self._handle_computation_is_pure(arm.children[-1])
            )
            for arm in matched.children
        ) and all(
            statement.type == ASTType.CALL_EXPRESSION
            and self._cps_supported_operation_result(self._node_semantic_type(statement))
            and self._handle_computation_is_pure(statement)
            or statement.type == ASTType.RETURN_STATEMENT
            and bool(statement.children)
            and (
                statement.children[0].type == ASTType.RESUME_EXPRESSION
                and self._handle_computation_is_pure(statement.children[0].children[0])
                or self._node_semantic_type(statement.children[0]) == signature.returns
                and self._handle_computation_is_pure(statement.children[0])
            )
            for statement in statements[position + 1 :]
        )

    def _emit_cps_clause_stage(self, statements, runner, request, layouts, *, owns_request, **options):
        if not statements or statements[0].type != ASTType.MATCH_STATEMENT:
            return super()._emit_cps_clause_stage(
                statements, runner, request, layouts, owns_request=owns_request, **options
            )
        matched = statements[0]
        subject_type = self._node_semantic_type(matched.value)
        subject = self._emit_expression(matched.value)
        if self._cps_owned_value_type(subject_type) and self._match_subject_is_owned(matched.value):
            name = f".sigil.effect.clause.subject.{len(self.module.globals)}"
            slot = self._entry_alloca(subject.type, name)
            self._builder.store(subject, slot)
            self._locals[name] = slot
            self._local_semantic_types[name] = subject_type
            options["owned_names"] = options.get("owned_names", frozenset()) | {name}
        result_slot = self._entry_alloca(runner.function_type.return_type, "clause.match.result")
        merge = self._builder.function.append_basic_block("clause_match_merge")
        for index, arm in enumerate(matched.children):
            selected = self._builder.function.append_basic_block("clause_match_arm")
            skipped = self._builder.function.append_basic_block("clause_match_next")
            self._builder.cbranch(self._emit_match_pattern(arm.children[0], subject, subject_type), selected, skipped)
            self._builder.position_at_end(selected)
            saved_locals, saved_types = self._locals, self._local_semantic_types
            if len(arm.children) == 3:
                if self._cps_clause_guard_performs(arm):
                    condition = arm.children[1]
                    name = f".sigil.effect.clause.guard.{len(self.module.globals)}"
                    binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [condition])
                    guard = ASTNode(ASTType.IDENTIFIER, name, token=condition.token)
                    self._synthetic_node_types[id(binding)] = BOOL
                    self._synthetic_node_types[id(guard)] = BOOL
                    subject_name = f"{name}.subject"
                    subject_slot = self._entry_alloca(subject.type, subject_name)
                    self._builder.store(subject, subject_slot)
                    self._locals = dict(saved_locals)
                    self._local_semantic_types = dict(saved_types)
                    self._locals[subject_name] = subject_slot
                    self._local_semantic_types[subject_name] = subject_type
                    subject_node = ASTNode(ASTType.IDENTIFIER, subject_name, token=matched.value.token)
                    self._synthetic_node_types[id(subject_node)] = subject_type
                    fallback = ASTNode(ASTType.MATCH_STATEMENT, subject_node, matched.children[index + 1 :])
                    branches = ASTNode(
                        ASTType.CONDITIONAL_STATEMENT,
                        children=[
                            ASTNode(ASTType.IF_STATEMENT, guard, [arm.children[-1], *statements[1:]]),
                            ASTNode(ASTType.ELSE_STATEMENT, children=[fallback, *statements[1:]]),
                        ],
                    )
                    value = self._emit_cps_clause_stage(
                        [binding, branches], runner, request, layouts, owns_request=owns_request, **options
                    )
                else:
                    guarded = self._builder.function.append_basic_block("clause_match_guard")
                    self._builder.cbranch(self._emit_expression(arm.children[1]), guarded, skipped)
                    self._builder.position_at_end(guarded)
                    value = self._emit_cps_clause_stage(
                        [arm.children[-1], *statements[1:]],
                        runner,
                        request,
                        layouts,
                        owns_request=owns_request,
                        **options,
                    )
            else:
                value = self._emit_cps_clause_stage(
                    [arm.children[-1], *statements[1:]], runner, request, layouts, owns_request=owns_request, **options
                )
            self._builder.store(value, result_slot)
            self._builder.branch(merge)
            self._locals, self._local_semantic_types = saved_locals, saved_types
            self._builder.position_at_end(skipped)
        self._builder.unreachable()
        self._builder.position_at_end(merge)
        return self._builder.load(result_slot)
