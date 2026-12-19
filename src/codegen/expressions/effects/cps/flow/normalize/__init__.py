"""Normalize CPS blocks to preserve evaluated prefixes across a suspension."""

from src.analyzer.types import BOOL
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

from .statement_values import StatementValueCPSCodegenMixin
from .statements import StatementCPSCodegenMixin as StatementCPSCodegenMixin
from .surface import SurfaceCPSCodegenMixin
from .wrappers import WrapperCPSCodegenMixin


class NormalizeCPSCodegenMixin(WrapperCPSCodegenMixin, StatementValueCPSCodegenMixin, SurfaceCPSCodegenMixin):
    def _cps_normalize_block(self, statements, path=""):
        body = []
        changed = False
        for index, statement in enumerate(statements):
            position = f"{path}.{index}" if path else str(index)
            replacement = self._cps_normalize_result_catch(statement, position)
            if replacement is not None:
                body.extend(replacement)
                changed = True
                continue
            replacement = self._cps_normalize_statement(statement, position)
            if replacement is None and statement.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}:
                replacement = self._cps_normalize_call_statement(statement, position)
            if replacement is not None:
                body.extend(replacement)
                changed = True
                continue
            replacement = self._cps_normalize_control_statement(statement, position)
            if replacement is not None:
                body.extend(replacement)
                changed = True
                continue
            if statement.type == ASTType.CONDITIONAL_STATEMENT:
                arms = []
                needs_expansion = any(
                    arm.type == ASTType.ELSE_IF_STATEMENT
                    and isinstance(arm.value, ASTNode)
                    and arm.value.type != ASTType.PERFORM_EXPRESSION
                    and not self._handle_computation_is_pure(arm.value)
                    for arm in statement.children[1:]
                )
                expanded = self._cps_conditional_arms(statement) if needs_expansion else None
                arm_changed = expanded is not None
                for arm_index, arm in enumerate(expanded if arm_changed else statement.children):
                    statements_in_arm, normalized = self._cps_normalize_block(arm.children, f"{position}.{arm_index}")
                    arms.append(
                        ASTNode(arm.type, arm.value, statements_in_arm, arm.token, dict(arm.metadata))
                        if normalized
                        else arm
                    )
                    arm_changed |= normalized
                condition = arms[0].value if arms else None
                condition_bindings = None
                if isinstance(condition, ASTNode) and condition.type != ASTType.PERFORM_EXPRESSION:
                    name = f".sigil.effect.condition.{position}"
                    binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [condition])
                    self._synthetic_node_types[self._keep_synthetic_node(binding)] = BOOL
                    self._analysis["node_types"][self._keep_synthetic_node(binding)] = BOOL
                    condition_bindings = self._cps_normalize_statement(binding, f"{position}.condition")
                    if condition_bindings is None and (
                        self._cps_effectful_call(condition) is not None
                        or self._cps_performed_expression(condition) is not None
                    ):
                        condition_bindings = [binding]
                    if condition_bindings is not None:
                        identifier = ASTNode(ASTType.IDENTIFIER, name, token=condition.token)
                        self._synthetic_node_types[self._keep_synthetic_node(identifier)] = BOOL
                        self._analysis["node_types"][self._keep_synthetic_node(identifier)] = BOOL
                        arm = arms[0]
                        arms[0] = ASTNode(arm.type, identifier, arm.children, arm.token, dict(arm.metadata))
                        arm_changed = True
                if arm_changed:
                    body.extend(condition_bindings or ())
                    body.append(
                        ASTNode(statement.type, statement.value, arms, statement.token, dict(statement.metadata))
                    )
                    changed = True
                    continue
            if statement.type in {ASTType.FOR_STATEMENT, ASTType.LOOP_STATEMENT}:
                start = len(statement.value) + 1 if statement.type == ASTType.FOR_STATEMENT else 0
                rewritten, normalized = self._cps_normalize_block(statement.children[start:], position)
                if (
                    statement.type == ASTType.LOOP_STATEMENT
                    and isinstance(statement.value, ASTNode)
                    and statement.value.type != ASTType.PERFORM_EXPRESSION
                    and not self._handle_computation_is_pure(statement.value)
                ):
                    name = f".sigil.effect.loop.condition.{position}"
                    binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [statement.value])
                    self._synthetic_node_types[self._keep_synthetic_node(binding)] = BOOL
                    self._analysis["node_types"][self._keep_synthetic_node(binding)] = BOOL
                    staged = self._cps_normalize_statement(binding, f"{position}.condition")
                    if staged is not None:
                        identifier = ASTNode(ASTType.IDENTIFIER, name, token=statement.value.token)
                        self._synthetic_node_types[self._keep_synthetic_node(identifier)] = BOOL
                        self._analysis["node_types"][self._keep_synthetic_node(identifier)] = BOOL
                        taken = ASTNode(ASTType.IF_STATEMENT, identifier, rewritten)
                        skipped = ASTNode(ASTType.ELSE_STATEMENT, children=[ASTNode(ASTType.BREAK_STATEMENT)])
                        branch = ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[taken, skipped])
                        body.append(ASTNode(ASTType.LOOP_STATEMENT, children=[*staged, branch], token=statement.token))
                        changed = True
                        continue
                if statement.type == ASTType.FOR_STATEMENT:
                    staged = self._cps_normalize_for_iterable(statement, rewritten, position, start)
                    if staged is not None:
                        body.extend(staged)
                        changed = True
                        continue
                if normalized:
                    body.append(
                        ASTNode(
                            statement.type,
                            statement.value,
                            [*statement.children[:start], *rewritten],
                            statement.token,
                            dict(statement.metadata),
                        )
                    )
                    changed = True
                    continue
            if statement.type == ASTType.TRY_STATEMENT:
                protected, normalized = self._cps_normalize_block(statement.value, position)
                if normalized:
                    rewritten = ASTNode(
                        statement.type, protected, statement.children, statement.token, dict(statement.metadata)
                    )
                    recovered = self._cps_normalize_result_catch(rewritten, position)
                    body.extend(recovered if recovered is not None else [rewritten])
                    changed = True
                    continue
            body.append(statement)
        if (
            len(body) > 1
            and body[-1].type == ASTType.TRY_STATEMENT
            and len(body[-1].children) == 1
            and body[-1].children[0].type == ASTType.FINALLY_CLAUSE
            and all(
                item.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                and item.children
                and self._handle_computation_is_pure(item.children[0])
                and not any(child.type == ASTType.TRY_EXPRESSION for child in self._nodes(item))
                for item in body[:-1]
            )
        ):
            final = body[-1]
            body = [ASTNode(ASTType.TRY_STATEMENT, [*body[:-1], *final.value], final.children, final.token)]
            changed = True
        return body, changed

    def _emit_normalized_cps_entry(self, node, function, signature, argument_offset):
        existing_types = set(self._synthetic_node_types)
        previous_return_type = getattr(self, "_cps_normalizing_return_type", None)
        self._cps_normalizing_return_type = signature.returns
        try:
            body, changed = self._cps_normalize_block(node.children)
            if not changed:
                return False
            transformed = ASTNode(
                ASTType.FUNCTION_DECLARATION,
                node.value,
                body,
                node.token,
                {"cps_normalized": True},
            )
            if self._emit_sequence_cps_entry(transformed, function, signature, argument_offset):
                node.metadata["cps_normalized"] = True
                return True
        finally:
            self._cps_normalizing_return_type = previous_return_type
            for node_id in self._synthetic_node_types.keys() - existing_types:
                self._analysis["node_types"].pop(node_id, None)
                del self._synthetic_node_types[node_id]
        return False
