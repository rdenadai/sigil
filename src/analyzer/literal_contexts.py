"""Types that call parameters and fields give to the literals written for them."""

from __future__ import annotations

from src.analyzer.conversions import arms_of
from src.analyzer.open_types import is_open
from src.analyzer.statements import INTEGER_LIMITS
from src.analyzer.types import (
    BYTE,
    FLOAT32,
    FLOAT64,
    INT8,
    INT64,
    ArrayType,
    CollectionType,
    JunctionType,
    MapType,
    OptionType,
    SemanticType,
    TupleType,
    UnionType,
    can_assign,
    entered_type,
    is_json,
)
from src.parser.schema import ASTNode, ASTType


def _holds_int8(kind: object) -> bool:
    """Tell whether ``kind`` stores an ``int8``, the one integer type narrower than a literal."""
    if kind == INT8:
        return True
    if is_json(kind):
        return False
    nested = [getattr(kind, name, None) for name in ("inner", "element", "key", "value")]
    return any(
        _holds_int8(item)
        for item in (*nested, *getattr(kind, "elements", ()), *getattr(kind, "members", ()))
        if isinstance(item, SemanticType)
    )


_COLLECTIONS = {
    ASTType.TUPLE_LITERAL,
    ASTType.LIST_LITERAL,
    ASTType.SET_LITERAL,
    ASTType.ARRAY_LITERAL,
    ASTType.MAP_LITERAL,
}


def _written_as(node, kind):
    """Tell whether a literal of this form can have the type, before its elements are known."""
    if node.type == ASTType.JUNCTION_LITERAL:
        return isinstance(kind, JunctionType) and kind.mode == str(getattr(node.value, "name", node.value)).lower()
    if node.type == ASTType.TUPLE_LITERAL:
        return isinstance(kind, TupleType) and (kind.variadic or len(kind.elements) == len(node.children))
    if node.type == ASTType.ARRAY_LITERAL:
        return isinstance(kind, ArrayType)
    if node.type == ASTType.MAP_LITERAL or node.type == ASTType.SET_LITERAL and not node.children:
        if isinstance(kind, MapType):
            return True
    return isinstance(kind, CollectionType) and kind.name.startswith(
        "list[" if node.type == ASTType.LIST_LITERAL else "set["
    )


class LiteralContextAnalyzerMixin:
    """Retypes literals that were visited before the type of their place was known."""

    def _literal_place(self, node):
        """Return what the place of a literal expects of it: in a union, the only member that is written that way."""
        expected = self._expected_expression_type
        while isinstance(expected, OptionType):
            expected = expected.inner
        members = self._written_members(node)
        return members[0] if len(members) == 1 else expected

    def _written_members(self, node):
        """Return the members of the expected union that a literal of this form can have."""
        expected = self._expected_expression_type
        while isinstance(expected, OptionType):
            expected = expected.inner
        if not isinstance(expected, UnionType):
            return []
        members = [member.inner if isinstance(member, OptionType) else member for member in expected.members]
        return [member for member in members if _written_as(node, member)]

    def _literal_member(self, value, expected):
        """Return the member of a union whose type a collection literal takes, or ``expected`` when there is none.

        ``[1]`` is a ``list[int32]`` by itself, and only the other types that its elements can take tell that a
        ``Union[list[int8], string]`` holds it.
        """
        while isinstance(expected, OptionType):
            expected = expected.inner
        if not isinstance(expected, UnionType) or value.type not in _COLLECTIONS:
            return expected
        if any(can_assign(member, self._node_type(value)) for member in expected.members):
            return expected
        return next((member for member in expected.members if self._can_become(value, member)), expected)

    def _can_become(self, value, kind):
        """Tell whether a literal can have this type. A condition of a refinement is not part of the answer."""
        while isinstance(kind, OptionType) and value.type != ASTType.NONE_LITERAL:
            kind = kind.inner
        kind = kind.wide or kind
        if isinstance(kind, UnionType):
            return any(self._can_become(value, member) for member in kind.members)
        slots = self._literal_slots(value, kind)
        if slots is None:
            source = self._own_type(value)
            if kind in INTEGER_LIMITS and source in INTEGER_LIMITS and kind != BYTE:
                number, (lowest, highest) = self._constant_integer(value), INTEGER_LIMITS[kind]
                return can_assign(kind, source) or number is not None and lowest <= number <= highest
            return can_assign(kind, source)
        written = self._node_type(value)
        if type(written) is not type(kind) or written.name.split("[")[0] != kind.name.split("[")[0]:
            return False
        if isinstance(kind, TupleType) and not kind.variadic and len(kind.elements) != len(value.children):
            return False
        return all(
            can_assign(kind, self._node_type(child))
            if child.type == ASTType.SPREAD_EXPRESSION
            else self._can_become(child, part)
            for child, part, _ in slots
        )

    def _own_type(self, value):
        """Return the type of an element before the literals beside it made it wider."""
        return self._value_type(value.children[0] if value.metadata.get("implicit_conversion") else value)

    def _contextualize_spread_literals(self, argument, parameters, position):
        source = argument.children[0]
        if source.type != ASTType.TUPLE_LITERAL:
            return
        for offset, item in enumerate(source.children):
            index = position + offset
            if index >= len(parameters):
                continue
            expected = parameters[index]
            self._close_literal(item, expected)
            expected = self._literal_member(item, expected)
            if not item.children and (
                item.type == ASTType.LIST_LITERAL
                and isinstance(expected, CollectionType)
                and expected.name.startswith("list[")
                or item.type == ASTType.ARRAY_LITERAL
                and isinstance(expected, ArrayType)
                and expected.length == 0
                or item.type == ASTType.SET_LITERAL
                and (isinstance(expected, MapType) or expected.name.startswith("set["))
            ):
                self._type_empty_literal(item, expected)
                continue
            if item.type == ASTType.TUPLE_LITERAL and isinstance(expected, TupleType):
                nested = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[item], token=item.token)
                element_types = expected.elements * len(item.children) if expected.variadic else expected.elements
                self._contextualize_spread_literals(nested, element_types, 0)
                continue
            if (
                item.type in {ASTType.LIST_LITERAL, ASTType.SET_LITERAL, ASTType.ARRAY_LITERAL}
                and isinstance(expected, (CollectionType, ArrayType))
                and item.children
            ):
                for child in item.children:
                    if child.type == ASTType.SPREAD_EXPRESSION and child.children[0].type == ASTType.LIST_LITERAL:
                        wrapper = ASTNode(type=ASTType.TUPLE_LITERAL, children=[child.children[0]], token=child.token)
                        nested = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[wrapper], token=child.token)
                        self._contextualize_spread_literals(nested, (expected,), 0)
                        self._record_type(child, self._value_type(child.children[0]))
                direct = [child for child in item.children if child.type != ASTType.SPREAD_EXPRESSION]
                children = ASTNode(type=ASTType.TUPLE_LITERAL, children=direct, token=item.token)
                nested = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[children], token=item.token)
                self._contextualize_spread_literals(nested, (expected.element,) * len(direct), 0)
                if any(
                    child.type == ASTType.SPREAD_EXPRESSION and not isinstance(self._node_type(child), CollectionType)
                    for child in item.children
                ):
                    continue
                element_type = self._common_elements(
                    tuple(
                        entered_type(
                            self._node_type(child).element
                            if child.type == ASTType.SPREAD_EXPRESSION
                            else self._node_type(child),
                            expected.element,
                        )
                        for child in item.children
                    ),
                    declared=True,
                )
                element_type = self._declared_protocol_element(element_type, expected.element, item)  # type: ignore[attr-defined]
                kind = (
                    ArrayType(element_type, len(item.children))
                    if item.type == ASTType.ARRAY_LITERAL
                    else CollectionType("set" if item.type == ASTType.SET_LITERAL else "list", element_type)
                )
                self._record_type(item, kind)
                continue
            if item.type == ASTType.MAP_LITERAL and isinstance(expected, MapType) and item.children:
                keys = [child.children[0] for child in item.children]
                entries = [child.children[1] for child in item.children]
                key_tuple = ASTNode(type=ASTType.TUPLE_LITERAL, children=keys, token=item.token)
                key_spread = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[key_tuple], token=item.token)
                self._contextualize_spread_literals(key_spread, (expected.key,) * len(keys), 0)
                children = ASTNode(type=ASTType.TUPLE_LITERAL, children=entries, token=item.token)
                nested = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[children], token=item.token)
                self._contextualize_spread_literals(nested, (expected.value,) * len(entries), 0)
                self._record_type(
                    item,
                    MapType(
                        self._common_elements(
                            tuple(entered_type(self._node_type(key), expected.key) for key in keys), declared=True
                        ),
                        self._declared_protocol_element(  # type: ignore[attr-defined]
                            self._common_elements(
                                tuple(entered_type(self._node_type(value), expected.value) for value in entries),
                                declared=True,
                            ),
                            expected.value,
                            item,
                        ),
                    ),
                )
                continue
            self._contextualize_integer_literal(item, expected)
        tuple_type = TupleType(tuple(self._node_type(item) for item in source.children))
        if is_open(tuple_type):
            return  # Another argument still has to close it.
        self._record_type(source, tuple_type)
        self._record_type(argument, tuple_type)
        for item, kind in zip(argument.metadata.get("spread_items", ()), tuple_type.elements):
            self._record_type(item, kind)

    def _contextualize_literal(self, value, expected):
        """Give the integer literals in ``value`` the ``int8`` type ``expected`` declares for them.

        Wider types already accept a literal. A value that fits as it is keeps its type, so
        its other diagnostics are not reported twice.
        """
        if value.type == ASTType.MATRIX_LITERAL:
            self._close_literal(value, expected)
            return
        place, expected = expected, self._literal_member(value, expected)
        if not _holds_int8(expected) or can_assign(expected, self._node_type(value)):
            return
        if value.type not in _COLLECTIONS:
            self._contextualize_integer_literal(value, place)
            return
        wrapper = ASTNode(type=ASTType.TUPLE_LITERAL, children=[value], token=value.token)
        spread = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[wrapper], token=value.token)
        self._contextualize_spread_literals(spread, (expected,), 0)

    def _contextualize_integer_literal(self, item, expected):
        place = expected
        while isinstance(expected, OptionType):
            expected = expected.inner
        own = self._own_type(item)
        if isinstance(expected, UnionType) and INT8 in expected.members and not can_assign(expected, own):
            expected = INT8
        if expected == INT8 and item.metadata.get("implicit_conversion"):
            # ``[small(), 9]`` is a list[int32] by itself, so ``small()`` was widened to stand beside the 9.
            self._restore_converted_operand(item)
            self._record_type(item, own)
        if own == INT8:
            return
        if expected == INT8 and (arms := arms_of(item)):
            for arm in arms:
                self._contextualize_integer_literal(arm, place)
            joined = self._join_arms(arms, [self._node_type(arm) for arm in arms])  # type: ignore[attr-defined]
            if can_assign(place, joined):
                self._record_type(item, joined)
            return
        literal = item.type == ASTType.INTEGER_LITERAL or (
            item.type == ASTType.UNARY_EXPRESSION
            and len(item.children) == 1
            and item.children[0].type == ASTType.INTEGER_LITERAL
        )
        if not literal:
            return
        self._validate_literal_range(expected, item, item)
        if expected == INT8:
            self._adopt_operand_type(item, expected)  # type: ignore[attr-defined]
            return
        if expected not in {INT64, FLOAT32, FLOAT64}:
            return
        number = self._constant_integer(item)
        if expected == INT64 or number is not None and not -(1 << 31) <= number < (1 << 31):
            self._record_type(item, expected)
            if item.type == ASTType.UNARY_EXPRESSION:
                self._record_type(item.children[0], expected)


__all__ = ["LiteralContextAnalyzerMixin"]
