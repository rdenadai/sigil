"""Numeric literals that take the type of the operand they meet."""

from __future__ import annotations

from collections.abc import Iterable

from src.analyzer.base import COLLECTION_LITERALS, AnalyzerBase
from src.analyzer.conversions import arms_of, is_floating, literal_only
from src.analyzer.expressions.comparisons import membership_targets
from src.analyzer.open_types import common_types
from src.analyzer.schema import SemanticError
from src.analyzer.type_parts import component_types, subject_members
from src.analyzer.types import (
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    TO_BASE,
    ArrayType,
    CollectionType,
    JunctionType,
    MapType,
    OptionType,
    SemanticType,
    TupleType,
    UnionType,
    UnknownType,
    substitute_type,
)
from src.analyzer.unary_ternary import signed_integer_literal
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType

_INTEGERS = {INT8, INT32, INT64}
_FLOATS = {FLOAT32, FLOAT64}
_OTHER_LITERALS = {
    ASTType.STRING_LITERAL,
    ASTType.CHAR_LITERAL,
    ASTType.BYTE_LITERAL,
    ASTType.BOOLEAN_LITERAL,
    ASTType.NONE_LITERAL,
}


def only_number(kind: SemanticType) -> SemanticType | None:
    """Return the number type in an `Option` or a union that has one, which a number literal beside it takes."""
    if not isinstance(kind, (OptionType, UnionType)):
        return None
    numbers = [member for member in subject_members(kind) or () if member in _INTEGERS | _FLOATS]
    return numbers[0] if len(numbers) == 1 else None


def is_literal_operand(node: ASTNode, *, integers_only: bool = False) -> bool:
    """A signed number, or a choice whose every possible result is such a number."""
    if arms := arms_of(node):
        return all(is_literal_operand(arm, integers_only=integers_only) for arm in arms)
    while node.type == ASTType.UNARY_EXPRESSION and node.value in {TokenOperator.MINUS, TokenOperator.PLUS}:
        node = node.children[0]
    return node.type == ASTType.INTEGER_LITERAL or not integers_only and node.type == ASTType.FLOAT_LITERAL


def searched_literal_type(
    literal: ASTNode, item: SemanticType, container: SemanticType | None = None
) -> SemanticType | None:
    """Return the type of a literal whose elements, or keys, are compared with an ``item``.

    A tuple is searched like a list, so it is one of any length.
    """
    if isinstance(item, (JunctionType, UnknownType)):
        return None
    if literal.type in {ASTType.LIST_LITERAL, ASTType.SET_LITERAL}:
        return CollectionType("list" if literal.type == ASTType.LIST_LITERAL else "set", item)
    if literal.type == ASTType.TUPLE_LITERAL:
        return TupleType((item,), True)
    if literal.type == ASTType.ARRAY_LITERAL:
        return ArrayType(item, len(literal.children))
    return MapType(item, container.value) if isinstance(container, MapType) else None


class LiteralOperandAnalyzerMixin(AnalyzerBase):
    def _literal_rank(self, value: ASTNode) -> int:
        """Return when a value decides a type that several values share: a number literal takes what the others decide.

        Of two literals, the one that fits fewer types decides: a floating one, then an integer beyond `int32`. The
        fields of a record ask before they are visited, when a value has no type yet.
        """
        if value.type == ASTType.MAP_ENTRY or value.type in COLLECTION_LITERALS or value.type == ASTType.TUPLE_LITERAL:
            # An element without a number, such as the key of `{'a': 1.0}`, has one type only.
            numbers = [part for part in value.children if part.type == ASTType.MAP_ENTRY or self._holds_number(part)]
            return min(map(self._literal_rank, numbers), default=0)
        if not literal_only(value):
            return 0
        if is_floating(value):
            return 1
        number = signed_integer_literal(value)
        return 2 if self._node_type(value) == INT64 or number is not None and not -(2**31) <= number < 2**31 else 3

    def _holds_number(self, value: ASTNode) -> bool:
        kind = self._node_type(value)
        if isinstance(kind, UnknownType):
            return value.type not in _OTHER_LITERALS
        return any(part in _INTEGERS | _FLOATS for part in component_types(kind))

    def _fit_number_literals(
        self, values: Iterable[tuple[SemanticType, ASTNode]], known: dict[str, SemanticType] | None = None
    ) -> dict[str, SemanticType]:
        """Give each number literal the type that the values beside it decide, and return the type parameters.

        ``values`` has the generic type and the value of each place, such as the arguments of one call. A conflict is
        left to the inference of the call, which reports it.
        """
        found = dict(known or {})
        for generic, value in sorted(values, key=lambda pair: self._literal_rank(pair[1])):
            kind = substitute_type(generic, found)
            if self._literal_rank(value) and kind != self._node_type(value) and not self._contains_type_parameter(kind):  # type: ignore[attr-defined]
                self._enter_number_literal(value, kind.wide or kind)
            try:
                self._infer_type_arguments(generic, self._node_type(value), found, value)  # type: ignore[attr-defined]
            except SemanticError:
                pass
        return found

    def _enter_number_literal(self, value: ASTNode, kind: SemanticType) -> None:
        """Give a value made only of number literals the type ``kind`` when a declaration would accept it."""
        if self._adopt_operand_type(value, kind):
            return
        self._contextualize_literal(value, kind)  # type: ignore[attr-defined]
        source = self._node_type(value)
        if not literal_only(value):
            self._enter_literal(value, kind)
        elif kind in _INTEGERS and source in _INTEGERS:
            self._validate_literal_range(kind, value, value)  # type: ignore[attr-defined]
            if not self._fold_integer(value, kind):  # type: ignore[attr-defined]
                self._convert_storage(value, kind, element=True)  # a ternary
        elif kind in _FLOATS and source in _INTEGERS | _FLOATS:
            self._convert_storage(value, kind, element=True)

    def _adopt_operand_type(self, literal: ASTNode, other: SemanticType) -> bool:
        """Give ``literal`` the type ``other`` when a declaration would accept it without a cast.

        An integer literal takes any integer or floating type, and a floating literal any
        floating type, so ``count + 1`` works for an ``int64`` count. The value must fit.
        """
        if other not in _INTEGERS | _FLOATS or self._node_type(literal) == other:
            return False
        # Check every result before changing any of them. A typed arm fixes the type of the choice.
        if not is_literal_operand(literal, integers_only=other in _INTEGERS):
            return False
        self._type_operand_literals(literal, other)
        return True

    def _type_operand_literals(self, node: ASTNode, kind: SemanticType) -> None:
        """Type the results without revisiting the condition, subject, patterns or guards."""
        if arms := arms_of(node):
            for arm in arms:
                self._type_operand_literals(arm, kind)
        elif kind in _INTEGERS:
            self._validate_literal_range(kind, node, node)  # type: ignore[attr-defined]
            # Fold each signed value separately, so -128 fits int8 without ever storing 128.
            node.metadata["folded_integer"] = signed_integer_literal(node)
        while node.type == ASTType.UNARY_EXPRESSION:
            self._record_type(node, kind)
            node = node.children[0]
        self._record_type(node, kind)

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
        """Give a literal compared with `==` the type that it has in a declaration of the other side."""
        kinds = [left, right]
        for index, literal in enumerate(node.children if len(node.children) == 2 else ()):
            kind, other = kinds[index], kinds[1 - index]
            if isinstance(other, JunctionType) or self._node_type(literal) != kind or kind == other:
                continue
            if (number := only_number(other)) is not None and self._adopt_operand_type(literal, number):
                kinds[index] = number
            else:
                self._enter_literal(literal, other)
                kinds[index] = self._node_type(literal)
        return kinds[0], kinds[1]

    def _enter_literal(self, literal: ASTNode, kind: SemanticType) -> bool:
        """Give a list, set, map, array or tuple literal the type ``kind`` when a declaration would accept it."""
        kind = substitute_type(kind, TO_BASE)  # A value that a refinement excludes is not equal; it is no error.
        self._close_literal(literal, kind)  # type: ignore[attr-defined]
        if literal.type not in COLLECTION_LITERALS and literal.type != ASTType.TUPLE_LITERAL:
            return False
        if not self._is_assignable(kind, self._node_type(literal), literal):  # type: ignore[attr-defined]
            return False
        self._convert_storage(literal, kind)  # type: ignore[attr-defined]
        return True

    def _enter_searched_literal(self, literal: ASTNode, item: SemanticType) -> SemanticType:
        """Give the literal after `in` elements of the type that is looked for, when its own cannot be compared."""
        if isinstance(self._node_type(literal), JunctionType) and literal.type == ASTType.JUNCTION_LITERAL:
            members = tuple([self._enter_searched_literal(child, item) for child in literal.children])
            literal.metadata["junction_resolved_member_types"] = members
            self._record_type(literal, JunctionType(self._node_type(literal).mode, members))  # type: ignore[attr-defined]
            return self._node_type(literal)
        container = self._node_type(literal)
        kind = searched_literal_type(literal, item, container)
        if kind is None or membership_targets(item, container):
            return container
        if not self._enter_literal(literal, kind) and isinstance(container, TupleType):
            # An `int8` is found in `(1, 300)`, as in `[1, 300]`, though 300 is none.
            any_length = TupleType((common_types(container.elements),), True) if container.elements else container
            if membership_targets(item, any_length):
                self._enter_literal(literal, any_length)
        return self._node_type(literal)

    def _writes_junction_field(self, node: ASTNode) -> bool:
        """Tell whether ``node`` assigns a field of every junction member, as the junction visitor does."""
        if node.type != ASTType.ASSIGNMENT_EXPRESSION:
            return False
        target = node.children[0]
        if target.type != ASTType.CLASS_MEMBER_ACCESS:
            return False
        receiver = self._field_receiver(target)  # type: ignore[attr-defined]
        return isinstance(getattr(receiver, "type", None), JunctionType)
