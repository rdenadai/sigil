"""Casts, and `try` on a `Result`."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.conversions import is_floating
from src.analyzer.expressions.comparisons import is_protocol_value
from src.analyzer.place_help import unwrap_help
from src.analyzer.schema import TypeMismatchError
from src.analyzer.types import COMPLEX, STRING, OptionType, ResultType, SemanticType, UnionType, can_assign
from src.parser.schema import ASTNode, ASTType


class ConversionExpressionAnalyzerMixin(AnalyzerBase):
    """Checks the expressions that take a value out of its type."""

    def _visit_CastExpression(self, node: ASTNode) -> ASTNode:
        from src.analyzer.types import can_cast

        if node.metadata.get("implicit_conversion"):
            self._restore_converted_operand(node)
            return self._safe_visit(node)
        target = self._annotation_type(node.value)
        for child in node.children:
            # Integer arithmetic keeps its own width, and the cast converts its result.
            if child.type != ASTType.BINARY_EXPRESSION or is_floating(child):
                self._declare_wide_literal(child, target, operand=True)  # type: ignore[call-arg]
            self._safe_visit(child)
        operands = [self._node_type(child) for child in node.children]
        if target == STRING and self._visit_text_cast(node):  # type: ignore[attr-defined]
            return node
        for source in operands:
            if target == COMPLEX and source == COMPLEX:
                self._raise_error("Cannot use complex as a complex component", node, TypeMismatchError, code="E0300")
            self._require_known(source)
            if not can_cast(source, target):
                inner = source.success if isinstance(source, ResultType) else source
                inner = inner.inner if isinstance(inner, OptionType) else inner
                self._raise_error(
                    f"Cannot cast {source} to {target}",
                    node,
                    TypeMismatchError,
                    code="E0300",
                    help=unwrap_help(source) if can_cast(inner, target) else None,
                )
        self._record_type(node, target)
        return node

    def _takes_error(self, expected: SemanticType, error: SemanticType, node: ASTNode) -> bool:
        """Report whether a function whose errors are `expected` can return this one."""
        if is_protocol_value(expected):
            return self._is_assignable(expected, error, node)  # type: ignore[attr-defined]
        return can_assign(expected, error)

    def _visit_TryExpression(self, node: ASTNode) -> ASTNode:
        if self._in_finally and not self._finally_catch_depth:
            self._raise_error("try in finally requires an exhaustive catch", node, TypeMismatchError, code="E0300")
        previous_expected = self._expected_expression_type
        expected_return = self._function_return_types[-1] if self._function_return_types else None
        declared = node.metadata.get("declared_type")
        if isinstance(expected_return, ResultType) and (place := declared or previous_expected) is not None:
            self._expected_expression_type = (
                place if isinstance(place, ResultType) else ResultType(place, expected_return.error)
            )
            # The value can still become an Option, a member of a union or a wider number. A type parameter stays exact.
            if (
                declared is not None
                and not isinstance(declared, (OptionType, UnionType))
                and self._contains_type_parameter(declared)  # type: ignore[attr-defined]
            ):
                self._declare_wide_literal(node.children[0], self._expected_expression_type)
        try:
            value = self._safe_visit(node.children[0])
        finally:
            self._expected_expression_type = previous_expected
        if (computation := self._computation_here()) is not None:  # type: ignore[attr-defined]
            computation.exit = computation.exit or node
        value_type = self._node_type(value)
        if isinstance(value_type, ResultType):
            failure_frames = getattr(self, "_try_failure_frames", ())
            if failure_frames:
                symbols, failures = failure_frames[-1]
                failures.append([symbol.compile_time_integer for symbol in symbols])
            if not self._function_return_types or not isinstance(self._function_return_types[-1], ResultType):
                self._raise_error(
                    "try expression requires enclosing function to return Result",
                    node,
                    TypeMismatchError,
                    code="E0300",
                )
            expected = self._function_return_types[-1]
            into_protocol = is_protocol_value(expected.error)
            if not self._takes_error(expected.error, value_type.error, node):
                self._raise_error(
                    "try expression error type is incompatible with enclosing Result",
                    node,
                    TypeMismatchError,
                    code="E0300",
                )
            if not into_protocol:  # The code of `try` makes the protocol value from the error alone.
                self._convert_storage(node.children[0], ResultType(value_type.success, expected.error))
            return self._record_type(node, value_type.success) and node
        self._require_known(value_type)
        self._raise_error("try expression requires Result value", node, TypeMismatchError, code="E0300")


__all__ = ["ConversionExpressionAnalyzerMixin"]
