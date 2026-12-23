"""Numeric literals that take the type of the operand they meet."""

from __future__ import annotations

import struct
from math import isfinite

from src.analyzer.base import AnalyzerBase
from src.analyzer.types import COMPLEX, FLOAT32, FLOAT64, INT8, INT32, INT64, JunctionType, SemanticType
from src.analyzer.unary_ternary import signed_integer_literal
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType

_INTEGERS = {INT8, INT32, INT64}
_FLOATS = {FLOAT32, FLOAT64}


def is_finite_in(kind: SemanticType, value: float) -> bool:
    """Tell whether ``value`` stays finite when it is rounded to a floating type."""
    try:
        struct.pack("f" if kind == FLOAT32 else "d", value)
    except OverflowError:
        return False
    return isfinite(value)


def literal_chain(node: ASTNode) -> list[ASTNode] | None:
    """Return the signs and the literal of a signed numeric literal, outermost first."""
    chain = []
    while node.type == ASTType.UNARY_EXPRESSION and node.value in {TokenOperator.MINUS, TokenOperator.PLUS}:
        chain.append(node)
        node = node.children[0]
    if node.type not in {ASTType.INTEGER_LITERAL, ASTType.FLOAT_LITERAL}:
        return None
    return [*chain, node]


class LiteralOperandAnalyzerMixin(AnalyzerBase):
    def _adopt_operand_type(self, literal: ASTNode, other: SemanticType) -> bool:
        """Give ``literal`` the type ``other`` when a declaration would accept it without a cast.

        An integer literal takes any integer or floating type, and a floating literal any
        floating type, so ``count + 1`` works for an ``int64`` count. The value must fit.
        """
        chain = literal_chain(literal)
        if chain is None or self._node_type(literal) == other:
            return False
        integer = chain[-1].type == ASTType.INTEGER_LITERAL
        if other not in (_INTEGERS | _FLOATS if integer else _FLOATS):
            return False
        number = signed_integer_literal(literal) if integer else None
        if integer and number is None:
            return False
        self._validate_literal_range(other, literal, literal)  # type: ignore[attr-defined]
        if other in _INTEGERS:
            # Codegen emits the folded value, so a sign never applies to an out-of-range magnitude.
            literal.metadata["folded_integer"] = number
        for node in chain:
            self._record_type(node, other)
        return True

    def _literal_operand_types(
        self, node: ASTNode, left: SemanticType, right: SemanticType
    ) -> tuple[SemanticType, SemanticType]:
        """Return the operand types of ``node`` after a literal operand takes the other operand's type.

        A compound assignment passes its target and value as the two children. A junction
        operand, or a junction field written in place, is checked once per member with the
        same literal, so that literal keeps its own type.
        """
        if left == right or len(node.children) != 2:
            return left, right
        first, second = node.children
        if self._writes_junction_field(node) or any(
            isinstance(self._node_type(child), JunctionType) for child in node.children
        ):
            return left, right
        if COMPLEX in {left, right}:
            for child in node.children:
                self._widen_literals(child, COMPLEX)
            return left, right
        if self._node_type(second) == right and self._adopt_operand_type(second, left):
            return left, left
        if self._node_type(first) == left and self._adopt_operand_type(first, right):
            return right, right
        return left, right

    def _writes_junction_field(self, node: ASTNode) -> bool:
        """Tell whether ``node`` assigns a field of every junction member, as the junction visitor does."""
        if node.type != ASTType.ASSIGNMENT_EXPRESSION:
            return False
        target = node.children[0]
        if target.type != ASTType.CLASS_MEMBER_ACCESS:
            return False
        if "junction_receiver_expression" in target.metadata:
            return True
        receiver = self.current_scope.lookup(str(target.value))
        return isinstance(getattr(receiver, "type", None), JunctionType)
