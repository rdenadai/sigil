"""Junction conditions in statements and ternaries."""

from __future__ import annotations

from typing import Any

from src.analyzer.comptime import merged_integer
from src.analyzer.schema import TypeMismatchError
from src.analyzer.types import BOOL, NONE, JunctionType, SemanticType, UnionType, UnknownType
from src.parser.schema import ASTNode, ASTType


class JunctionStatementAnalyzerMixin:
    def _visit_IfStatement(self: Any, node: ASTNode) -> None:
        condition = self._safe_visit(node.value)
        condition_type = self._node_type(condition)
        if not isinstance(condition_type, UnknownType) and not (
            condition_type == BOOL or self._junction_contains_only_bools(condition_type)
        ):
            self._raise_error("If condition requires bool", node, TypeMismatchError, code="E0300")
        symbols = self._written_constant_symbols(node.children)  # type: ignore[attr-defined]
        before = [symbol.compile_time_integer for symbol in symbols]
        self._visit_scoped_children(node.children)
        literal = str(node.value.value).lower() if node.value.type == ASTType.BOOLEAN_LITERAL else None
        for symbol, original in zip(symbols, before, strict=True):
            if literal == "false":
                self._set_compile_time_integer(symbol, original)  # type: ignore[attr-defined]
            elif literal != "true":
                self._set_compile_time_integer(symbol, merged_integer(symbol.compile_time_integer, original))  # type: ignore[attr-defined]

    _visit_ElseIfStatement = _visit_IfStatement

    def _visit_LoopStatement(self: Any, node: ASTNode) -> None:
        if node.value is not None:
            condition = self._safe_visit(node.value)
            condition_type = self._node_type(condition)
            if not isinstance(condition_type, UnknownType) and not (
                condition_type == BOOL or self._junction_contains_only_bools(condition_type)
            ):
                self._raise_error("Loop condition requires bool", node, TypeMismatchError, code="E0300")
        return super()._visit_LoopStatement(node)  # type: ignore[misc]

    def _visit_AssertStatement(self: Any, node: ASTNode) -> None:
        condition = self._safe_visit(node.children[0])
        condition_type = self._node_type(condition)
        if not isinstance(condition_type, UnknownType) and not (
            condition_type == BOOL or self._junction_contains_only_bools(condition_type)
        ):
            self._raise_error(
                f"assert requires bool condition, got {condition_type}",
                node,
                TypeMismatchError,
                code="E0300",
            )

    def _reject_branch_without_value(self: Any, branches: list[ASTNode]) -> None:
        for branch in branches:
            if branch.type != ASTType.NONE_LITERAL and self._node_type(branch) == NONE:
                self._raise_error(
                    "This branch of the ternary has no value",
                    branch,
                    TypeMismatchError,
                    code="E0300",
                    help="Use an `if` statement to choose what runs, or give the branch a value",
                )

    def _visit_TernaryExpression(self: Any, node: ASTNode) -> ASTNode:
        condition = self._visit_expecting(node.children[0], None)
        condition_type = self._node_type(condition)
        if not isinstance(condition_type, UnknownType) and not (
            condition_type == BOOL or self._junction_contains_only_bools(condition_type)
        ):
            self._raise_error("Ternary condition requires bool", node, TypeMismatchError, code="E0300")
        expected = getattr(self, "_junction_expression_contexts", {}).get(id(node)) or self._expected_expression_type
        previous_expected = self._expected_expression_type
        self._expected_expression_type = expected
        try:
            true_value, false_value = self._visit_ternary_branches(node, condition)  # type: ignore[attr-defined]
        finally:
            self._expected_expression_type = previous_expected
        true_type = self._node_type(true_value)
        false_type = self._node_type(false_value)
        result_type: SemanticType
        if isinstance(true_type, JunctionType) and isinstance(false_type, JunctionType):
            if true_type.mode != false_type.mode:
                self._raise_error(
                    "Ternary junction branches must use the same mode", node, TypeMismatchError, code="E0382"
                )
            if isinstance(expected, JunctionType):
                if not self._is_assignable(expected, true_type, node) or not self._is_assignable(
                    expected, false_type, node
                ):
                    self._raise_error(
                        f"Ternary branch type is not allowed by expected junction type {expected}",
                        node,
                        TypeMismatchError,
                        code="E0382",
                    )
                result_type = expected
            else:
                result_type = JunctionType(true_type.mode, (*true_type.members, *false_type.members))
        elif isinstance(true_type, JunctionType) or isinstance(false_type, JunctionType):
            self._raise_error(
                "Ternary branches must both be junctions or both be scalar values",
                node,
                TypeMismatchError,
                code="E0382",
            )
        else:
            result_type = self._join_arms(node.children[1:], [true_type, false_type])
        if result_type == NONE or self._expected_expression_type is None:
            self._reject_branch_without_value(node.children[1:])
        if result_type == NONE:
            self._raise_error("Ternary result cannot be none", node, TypeMismatchError, code="E0373")
        if self._expected_expression_type is None:
            self._reject_none_union_member(result_type, node)
        for branch in node.children[1:]:
            self._convert_storage(branch, result_type)
            if isinstance(result_type, UnionType):
                self._enter_union(branch, result_type)
        return self._record_type(node, result_type) and node
