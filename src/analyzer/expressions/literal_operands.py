"""Numeric literals that take the type of the operand they meet."""

from __future__ import annotations

from src.analyzer.base import COLLECTION_LITERALS, AnalyzerBase
from src.analyzer.open_literals import is_open
from src.analyzer.type_parts import subject_members
from src.analyzer.types import (
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    JunctionType,
    OptionType,
    SemanticType,
    UnionType,
    can_assign,
)
from src.analyzer.unary_ternary import signed_integer_literal
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType

_INTEGERS = {INT8, INT32, INT64}
_FLOATS = {FLOAT32, FLOAT64}


def only_number(kind: SemanticType) -> SemanticType | None:
    """Return the number type in an `Option` or a union that has one, which a number literal beside it takes."""
    if not isinstance(kind, (OptionType, UnionType)):
        return None
    numbers = [member for member in subject_members(kind) or () if member in _INTEGERS | _FLOATS]
    return numbers[0] if len(numbers) == 1 else None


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
        operand adapted its literals before, and a junction field written in place is checked
        once per member with the same literal, so that literal keeps its own type.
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

    def _compared_literal_types(
        self, node: ASTNode, left: SemanticType, right: SemanticType
    ) -> tuple[SemanticType, SemanticType]:
        """Give a literal compared with an `Option` or a union the type that it has as a value of that type."""
        kinds = [left, right]
        for index, literal in enumerate(node.children if len(node.children) == 2 else ()):
            kind, other = kinds[index], kinds[1 - index]
            if not isinstance(other, (OptionType, UnionType)) or self._node_type(literal) != kind or kind == other:
                continue
            if (number := only_number(other)) is not None and self._adopt_operand_type(literal, number):
                kinds[index] = number
            elif literal.type in COLLECTION_LITERALS or literal.type == ASTType.TUPLE_LITERAL or is_open(kind):
                self._close_literal(literal, other)  # type: ignore[attr-defined]
                if can_assign(other, self._node_type(literal)):
                    self._convert_storage(literal, other)  # type: ignore[attr-defined]
                kinds[index] = self._node_type(literal)
        return kinds[0], kinds[1]

    def _writes_junction_field(self, node: ASTNode) -> bool:
        """Tell whether ``node`` assigns a field of every junction member, as the junction visitor does."""
        if node.type != ASTType.ASSIGNMENT_EXPRESSION:
            return False
        target = node.children[0]
        if target.type != ASTType.CLASS_MEMBER_ACCESS:
            return False
        receiver = self._field_receiver(target)  # type: ignore[attr-defined]
        return isinstance(getattr(receiver, "type", None), JunctionType)
