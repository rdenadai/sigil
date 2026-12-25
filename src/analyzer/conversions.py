"""Implicit conversions that build new storage.

Containers store their elements inline, so a ``list[int32]`` cannot be read as
a ``list[int64]``. Where a value meets a wider declared type, the analyzer turns
the expression into an explicit conversion and code generation copies it.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from itertools import cycle

from src.analyzer.base import AnalyzerBase
from src.analyzer.matrix.elements import matrix_element_context
from src.analyzer.open_types import is_open
from src.analyzer.types import (
    BYTE,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    COMPLEX,
    ArrayType,
    CollectionType,
    FunctionType,
    GenericType,
    IteratorType,
    JunctionType,
    MapType,
    OptionType,
    RangeType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    UnionType,
    can_assign,
)
from src.analyzer.schema import TypeMismatchError
from src.analyzer.unary_ternary import signed_integer_literal
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType


_SCALARS = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64}
_NUMBER_LITERALS = {ASTType.INTEGER_LITERAL, ASTType.FLOAT_LITERAL}
_ARITHMETIC = {
    TokenOperator.PLUS,
    TokenOperator.MINUS,
    TokenOperator.MULTIPLY,
    TokenOperator.DIVIDE,
    TokenOperator.FLOOR_DIV,
    TokenOperator.MOD,
    TokenOperator.POWER,
}
# Integers that the floating type cannot all represent, so two of them can become one value.
_INEXACT = {FLOAT32: {INT32, INT64}, FLOAT64: {INT64}, COMPLEX: {INT64}}
COLLECTION_LITERALS = {
    ASTType.TUPLE_LITERAL,
    ASTType.LIST_LITERAL,
    ASTType.ARRAY_LITERAL,
    ASTType.MATRIX_LITERAL,
    ASTType.SET_LITERAL,
    ASTType.MAP_LITERAL,
    ASTType.JUNCTION_LITERAL,
}
_ELEMENT_OPERATIONS = {
    "array.contains",
    "array.get",
    "array.set",
    "list.append",
    "list.contains",
    "list.get",
    "list.insert",
    "list.search",
    "list.set",
    "map.contains",
    "map.get",
    "map.remove",
    "map.set",
    "set.add",
    "set.contains",
    "set.remove",
}


def _literal_elements(node: ASTNode, kind: SemanticType | None) -> Iterator[tuple[ASTNode, SemanticType]]:
    """Pair each value written in a collection literal with the type its slot declares."""
    if node.type == ASTType.TUPLE_LITERAL and isinstance(kind, TupleType):
        yield from zip(node.children, cycle(kind.elements) if kind.variadic else kind.elements)
    elif node.type == ASTType.MAP_LITERAL and isinstance(kind, MapType):
        for entry in node.children:
            yield from zip(entry.children, (kind.key, kind.value))
    elif node.type == ASTType.JUNCTION_LITERAL and isinstance(kind, JunctionType):
        yield from zip(node.children, cycle(kind.members) if len(kind.members) == 1 else kind.members)
    elif node.type == ASTType.MATRIX_LITERAL:
        element = matrix_element_context(kind)
        yield from ((child, element) for child in node.children if element is not None)
    elif isinstance(kind, (CollectionType, ArrayType)):
        # A spread contributes elements, so its source is declared with the whole type.
        for child in node.children:
            yield child, kind if child.type == ASTType.SPREAD_EXPRESSION else kind.element


def stores_elements(operation: str) -> bool:
    """Report whether a container operation reads its arguments from element slots."""
    return operation in _ELEMENT_OPERATIONS


def stores_key(operation: str, index: int) -> bool:
    """Report whether a container operation compares an argument with its keys."""
    return index == 0 and operation.startswith(("map.", "set."))


def _widens_scalar(target: SemanticType, source: SemanticType) -> bool:
    while isinstance(target, OptionType):
        target = target.inner
        source = source.inner if isinstance(source, OptionType) else source
    return target != source and target in _SCALARS and source in _SCALARS and can_assign(target, source)


def _components(kind: SemanticType) -> tuple[SemanticType, ...]:
    """Return the types of the values that a value of this type holds."""
    if isinstance(kind, OptionType):
        return (kind.inner,)
    if isinstance(kind, ResultType):
        return (kind.success, kind.error)
    if isinstance(kind, MapType):
        return (kind.key, kind.value)
    if isinstance(kind, (ArrayType, CollectionType, IteratorType, RangeType)):
        return (kind.element,)
    if isinstance(kind, TupleType):
        return kind.elements
    if isinstance(kind, GenericType) and isinstance(kind.base, RecordType):
        return kind.arguments
    return ()


def _component_pairs(
    target: SemanticType, source: SemanticType
) -> tuple[tuple[SemanticType, SemanticType], ...] | None:
    """Pair the components of two types with the same shape."""
    if isinstance(target, TupleType) and isinstance(source, TupleType) and target.variadic and not source.variadic:
        return tuple((target.elements[0], element) for element in source.elements)
    expected, actual = _components(target), _components(source)
    if not expected or type(target) is not type(source) or len(expected) != len(actual):
        return None
    if target.name.split("[", 1)[0] != source.name.split("[", 1)[0]:
        return None
    return tuple(zip(expected, actual, strict=True))


def _same_storage(target: SemanticType, source: SemanticType) -> bool:
    """Compare two types, ignoring refinements, and names that a callable type may carry."""
    target, source = target.wide or target, source.wide or source
    if target == source or isinstance(target, FunctionType) and isinstance(source, FunctionType):
        return True
    if isinstance(target, TupleType) and isinstance(source, TupleType) and target.variadic != source.variadic:
        return False
    pairs = _component_pairs(target, source)
    return pairs is not None and all(_same_storage(*pair) for pair in pairs)


def _union_member(target: UnionType, source: SemanticType) -> SemanticType | None:
    if source in target.members:
        return source
    return next((member for member in target.members if can_assign(member, source)), None)


def _requires_payload_conversion(target: SemanticType, source: SemanticType) -> bool:
    """Report whether the payload of an optional must be converted: a union stores a tag with its value."""
    if isinstance(target, OptionType) and not isinstance(source, OptionType):
        return _requires_payload_conversion(target.inner, source)
    return (
        isinstance(target, UnionType)
        and not _same_storage(target, source)
        or requires_storage_conversion(target, source)
    )


def requires_storage_conversion(target: SemanticType, source: SemanticType) -> bool:
    """Report whether an assignable source must be copied into the target's storage."""
    if _same_storage(target, source):
        return False
    if isinstance(target, OptionType):
        if isinstance(source, OptionType):
            return _requires_payload_conversion(target.inner, source.inner)
        return requires_storage_conversion(target.inner, source)
    if isinstance(target, JunctionType) and isinstance(source, JunctionType):
        # Each member carries its own type, so only a member of another type must change.
        return any(member not in target.members for member in source.members)
    if isinstance(source, UnionType):
        return True  # The value is behind a tag, which another type does not have or numbers in another way.
    if isinstance(target, UnionType):
        member = _union_member(target, source)
        return member is not None and requires_storage_conversion(member, source)
    # Every other value stores its components inline, so any difference changes the layout.
    return _component_pairs(target, source) is not None


def _merges_values(target: SemanticType, source: SemanticType) -> bool:
    """Report whether two different source values can become equal in the target type."""
    if target == source:
        return False
    if isinstance(target, OptionType) and not isinstance(source, OptionType):
        return _merges_values(target.inner, source)
    if source in _INEXACT.get(target, ()):
        return True
    return any(_merges_values(*pair) for pair in _component_pairs(target, source) or ())


def merges_keys(target: SemanticType, source: SemanticType) -> bool:
    """Report whether a conversion can merge map keys or set elements."""
    if target == source:
        return False
    if isinstance(source, UnionType):
        return any(merges_keys(target, member) for member in source.members)
    if isinstance(target, UnionType):
        member = _union_member(target, source)
        return member is not None and merges_keys(member, source)
    if isinstance(target, OptionType) and not isinstance(source, OptionType):
        return merges_keys(target.inner, source)
    pairs = _component_pairs(target, source) or ()
    has_keys = isinstance(target, MapType) or isinstance(target, CollectionType) and target.name.startswith("set[")
    return bool(pairs) and has_keys and _merges_values(*pairs[0]) or any(merges_keys(*pair) for pair in pairs)


_CHOICES = {ASTType.TERNARY_EXPRESSION, ASTType.MATCH_EXPRESSION}


def _operands(node: ASTNode) -> list[ASTNode]:
    """Return the nodes that give an expression its value; the condition of a ternary does not."""
    return arms_of(node) if node.type in _CHOICES else node.children


def _without_options(kind: SemanticType) -> SemanticType:
    while isinstance(kind, OptionType):
        kind = kind.inner
    return kind


def arms_of(node: ASTNode) -> list[ASTNode]:
    """Return the values that a match or a ternary chooses from."""
    if node.type == ASTType.MATCH_EXPRESSION:
        return [arm.children[-1] for arm in node.children]
    return node.children[1:] if node.type == ASTType.TERNARY_EXPRESSION else []


def written_list(node: ASTNode) -> bool:
    """Report whether a value is a list literal, or chooses one, so its elements can still take a type."""
    return node.type == ASTType.LIST_LITERAL or any(map(written_list, arms_of(node)))


def only_written_lists(node: ASTNode) -> bool:
    """Report whether every value that this one can be is a list literal."""
    arms = arms_of(node)
    return all(map(only_written_lists, arms)) if arms else node.type == ASTType.LIST_LITERAL


def _operator(node: ASTNode) -> object:
    """Return a binary operator; an analyzed expression holds it between the values of its operands."""
    return node.value[1] if isinstance(node.value, list) else node.value


def is_floating(node: ASTNode) -> bool:
    """Tell whether a value made only of numeric literals is a floating value."""
    return (
        node.type == ASTType.FLOAT_LITERAL
        or node.type == ASTType.BINARY_EXPRESSION
        and _operator(node) == TokenOperator.DIVIDE
        or any(is_floating(operand) for operand in _operands(node))
    )


def literal_only(node: ASTNode) -> bool:
    """Tell whether a value is made only of signed numeric literals, so no operand gives it a type."""
    if node.type == ASTType.BINARY_EXPRESSION:
        if _operator(node) not in _ARITHMETIC:
            return False
    elif node.type != ASTType.UNARY_EXPRESSION and node.type not in _CHOICES:
        return node.type in _NUMBER_LITERALS
    return all(literal_only(operand) for operand in _operands(node))


def sign_arms(node: ASTNode) -> None:
    """Write `-(c ? 1 : 2)` as `c ? -1 : -2`, in place, when the values are only literals.

    Each literal then takes a type with its sign, as `-1` does: a type such as `int8` holds `-128` and not `128`.
    """
    choice = node.children[0]
    if node.value != TokenOperator.MINUS:
        return
    if choice.type == ASTType.UNARY_EXPRESSION:
        sign_arms(choice)
    if choice.type in _CHOICES and literal_only(choice):
        _push_sign(node, choice)


def _push_sign(node: ASTNode, choice: ASTNode) -> None:
    """Turn a sign before a choice into the choice, with the sign before each of its values."""

    def signed(value: ASTNode) -> ASTNode:
        if value.type == ASTType.UNARY_EXPRESSION and value.value == TokenOperator.MINUS:
            return value.children[0]
        arm = ASTNode(ASTType.UNARY_EXPRESSION, node.value, [value], node.token)
        if value.type in _CHOICES:
            _push_sign(arm, value)
        return arm

    if choice.type == ASTType.TERNARY_EXPRESSION:
        children = [choice.children[0], *map(signed, choice.children[1:])]
    else:
        children = [
            ASTNode(arm.type, arm.value, [*arm.children[:-1], signed(arm.children[-1])], arm.token, arm.metadata)
            for arm in choice.children
        ]
    node.type, node.value, node.children, node.metadata = choice.type, choice.value, children, choice.metadata


def _wide_integer(node: ASTNode, operands: list[int | None]) -> int | None:
    """Compute integer arithmetic whose operands are known, when every value of it fits ``int64``."""
    left, right = operands
    if left is None or right is None:
        return None
    match _operator(node):
        case TokenOperator.PLUS:
            result = left + right
        case TokenOperator.MINUS:
            result = left - right
        case TokenOperator.MULTIPLY:
            result = left * right
        case TokenOperator.FLOOR_DIV if right:
            result = left // right
        case TokenOperator.MOD if right:
            result = left % right
        case TokenOperator.POWER if 0 <= right < 64:
            result = left**right
        case _:
            return None
    return result if -(2**63) <= result < 2**63 else None


def _declare_literals(node: ASTNode, kind: SemanticType) -> int | None:
    """Declare the literals of a value made only of them, and return the value of an integer.

    Integer arithmetic beyond ``int32`` becomes its value: a floating type cannot hold each of
    its operands exactly, so ``5000000007 % 10`` is computed first and converted after.
    """
    node.metadata["declared_literal_type"] = kind
    operands = [_declare_literals(operand, kind) for operand in _operands(node)]
    if node.type == ASTType.INTEGER_LITERAL:
        return signed_integer_literal(node)
    if node.type == ASTType.UNARY_EXPRESSION and operands[0] is not None:
        return -operands[0] if node.value == TokenOperator.MINUS else None
    if node.type != ASTType.BINARY_EXPRESSION:
        return None
    result = _wide_integer(node, operands)
    if result is not None and any(not -(2**31) <= value < 2**31 for value in operands if value is not None):
        node.type, node.value, node.children = ASTType.INTEGER_LITERAL, str(result), []
    return result


def _literal_target(target: SemanticType, source: SemanticType) -> SemanticType:
    """Return the type that a literal of type ``source`` takes inside an optional or a union."""
    while isinstance(target, (OptionType, UnionType)):
        inner = target.inner if isinstance(target, OptionType) else _union_member(target, source)
        if inner is None:
            break
        target = inner
    return target


_KEEP_DECLARED_TYPE = frozenset({ASTType.MATCH_EXPRESSION, ASTType.TRY_EXPRESSION, ASTType.HANDLE_EXPRESSION})


class ConversionAnalyzerMixin(AnalyzerBase):
    """Rewrites expressions whose storage does not match their declared type."""

    def _visit_UnaryExpression(self, node: ASTNode) -> ASTNode:
        sign_arms(node)
        if node.type != ASTType.UNARY_EXPRESSION:
            return self._safe_visit(node)
        return super()._visit_UnaryExpression(node)  # type: ignore[misc]

    def _declare_wide_literal(self, node: ASTNode, kind: SemanticType | None, *, operand: bool = False) -> None:
        """Let a numeric literal take the floating type its value is declared with.

        Arithmetic made only of literals passes the type to its operands. Mixed arithmetic
        does not: its literals take the type of the operand they meet. A `match` keeps the type for its arms,
        and so does a node that has its value from one, but not as an `operand` of the value, as in `total += match ...`.
        """
        if node.type == ASTType.UNARY_EXPRESSION:
            sign_arms(node)
        if node.type in _KEEP_DECLARED_TYPE:
            node.metadata["declared_type"] = None if operand else kind
        place = kind
        while isinstance(kind, OptionType):
            kind = kind.inner
        kind = kind and (kind.wide or kind)
        if node.type == ASTType.MATCH_EXPRESSION:  # Each arm enters a union with its own type.
            for arm in arms_of(node):
                self._declare_wide_literal(arm, place, operand=operand)
        elif literal_only(node):
            if isinstance(kind, UnionType) and is_floating(node):
                kind = _literal_target(kind, FLOAT32)
            if kind in {FLOAT32, FLOAT64, COMPLEX}:
                # A complex value stores its components as float64.
                _declare_literals(node, FLOAT64 if kind == COMPLEX else kind)
        elif node.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION}:
            self._declare_wide_literal(node.children[0], place, operand=operand)
        elif node.type == ASTType.TERNARY_EXPRESSION:
            for branch in node.children[1:]:
                self._declare_wide_literal(branch, place, operand=operand)
        elif node.type in COLLECTION_LITERALS:
            for element, element_type in _literal_elements(node, kind):
                self._declare_wide_literal(element, element_type)

    def _widen_literals(self, node: ASTNode, target: SemanticType) -> bool:
        """Give the literals of a float32 value the float64 precision that its use turns out to need."""
        if (
            self._node_type(node) != FLOAT32
            or _literal_target(target, FLOAT32) not in {FLOAT64, COMPLEX}
            or not literal_only(node)
        ):
            return False
        pending = [node]
        while pending:
            part = pending.pop()
            if self._node_type(part) == FLOAT32:
                self._record_type(part, FLOAT64)
            pending.extend(_operands(part))
        return True

    def _convert_storage(
        self, node: ASTNode, target: SemanticType, *, element: bool = False, key: bool = False
    ) -> None:
        """Convert ``node`` in place, so that every reference to it sees the converted value.

        ``element`` marks a value written to a container slot. Scalars are widened
        there too, because no later stage does it. ``key`` marks a map key or a set
        element, whose conversion must keep different values different.
        """
        if target.wide is not None:
            return  # `_placed_type` made it a value of the base type, and checked it.
        self._close_literal(node, target)  # type: ignore[attr-defined]
        self._undo_conversion_before_union(node, target)
        literal_target = _literal_target(target, self._node_type(node))
        slots = self._literal_slots(node, literal_target)
        if slots is not None:
            self._keep_floats(slots, self._literal_slots(node, self._node_type(node)) or ())
            for child, kind, is_key in slots:
                if child.type == ASTType.SPREAD_EXPRESSION:
                    self._reject_merged_spread(child, kind)
                    if isinstance(literal_target, CollectionType) and written_list(child.children[0]):
                        self._convert_storage(child.children[0], literal_target)
                        self._record_type(child, self._value_type(child.children[0]))
                else:
                    self._convert_storage(child, kind, element=True, key=is_key or key)
            if not self._contains_unknown(literal_target) and (slots or not is_open(self._node_type(node))):
                # The literal is built in its declared type, so it never needs a copy. An empty one that is still
                # open has no single type to take.
                self._record_type(node, literal_target)
            return
        source = self._node_type(node)
        if source == target or self._contains_unknown(source) or self._contains_unknown(target):
            return
        if self._widen_literals(node, target):
            return
        if merges_keys(target, source) or (
            key and signed_integer_literal(node) is None and _merges_values(target, source)
        ):
            self._reject_merged_keys(node, target, source)
        # A union keeps the type of each arm, which the common type of the arms may have widened.
        arms = arms_of(node)
        held = _without_options(target)
        members = held.members if isinstance(held, UnionType) else ()
        if arms and isinstance(source, UnionType) and not set(source.members) <= set(members):
            # The arms entered a union of their own types, which is not the one that the declaration asks for.
            self._leave_union(node)
        in_union = isinstance(_without_options(target), UnionType)
        if arms and not in_union and isinstance(_without_options(source), UnionType):
            # The union only held arms of different types. Each one enters the type that takes the choice.
            for arm in arms:
                self._convert_storage(arm, target, element=element, key=key)
            self._record_type(node, target)
            return
        # An int64 arm beside a float32 one has to become a float32 before a union can hold it.
        whole = in_union and not all(self._conforms(target, self._node_type(arm), arm) for arm in arms)  # type: ignore[attr-defined]
        by_arm = in_union and not whole and node.type == ASTType.TERNARY_EXPRESSION
        if (
            not by_arm
            and not whole
            and not requires_storage_conversion(target, source)
            and not (element and _widens_scalar(target, source) and node.type not in _NUMBER_LITERALS)
        ):
            return
        if arms and not whole:
            # Arms may have different types, such as ``None`` and a list, so each one is converted.
            for arm in arms:
                self._convert_storage(arm, target, element=element, key=key)
                if by_arm:
                    self._enter_union(arm, target)
            self._record_type(node, target)
            return
        self._wrap_conversion(node, source)
        if whole:
            node.metadata["whole_choice"] = True
        self._record_type(node, target)

    def _enter_union(self, node: ASTNode, target: SemanticType) -> None:
        """Convert an arm of a ternary to the union that all arms share."""
        if self._node_type(node) != target:
            self._wrap_conversion(node, self._node_type(node))
            self._record_type(node, target)

    def _keep_floats(
        self, slots: list[tuple[ASTNode, SemanticType, bool]], joined: Sequence[tuple[ASTNode, SemanticType, bool]]
    ) -> None:
        """Convert the integers of a list of floats before its elements enter a union that has no such integer."""
        for (child, kind, _), (_, own, _) in zip(slots, joined, strict=False):
            source = self._node_type(child)
            if (
                child.type != ASTType.SPREAD_EXPRESSION
                and own in {FLOAT32, FLOAT64}
                and source != own
                and isinstance(_without_options(kind), UnionType)
                and not can_assign(kind, source)
            ):
                self._wrap_conversion(child, source)
                self._record_type(child, own)

    def _leave_union(self, node: ASTNode) -> None:
        """Give each arm of a choice its own type again, before the arms are built as parts of a wider list."""
        for arm in arms_of(node):
            if arm.metadata.get("implicit_conversion") and isinstance(self._node_type(arm), UnionType):
                original = self._value_type(arm.children[0])
                self._restore_converted_operand(arm)
                self._record_type(arm, original)
            self._leave_union(arm)

    def _undo_conversion_before_union(self, node: ASTNode, target: SemanticType) -> None:
        """Let a value beside others of a wider type keep its own type when a union can hold it."""
        target = _without_options(target)
        if not isinstance(target, UnionType) or not node.metadata.get("implicit_conversion"):
            return
        original = self._value_type(node.children[0])
        if original in target.members or node.metadata.get("whole_choice"):
            self._restore_converted_operand(node)
            self._record_type(node, original)

    def _wrap_conversion(self, node: ASTNode, source: SemanticType) -> None:
        """Make ``node`` the conversion of its former self, whose type is ``source``; the caller records the new type."""
        if not node.metadata.get("implicit_conversion"):
            operand = ASTNode(node.type, node.value, node.children, node.token, node.metadata)
            written = self._value_type(node)
            self._record_type(operand, written if written.wide == source else source)
            node.type = ASTType.CAST_EXPRESSION
            node.value = None
            node.children = [operand]
            node.metadata = {"implicit_conversion": True}

    @staticmethod
    def _literal_slots(node: ASTNode, target: SemanticType) -> list[tuple[ASTNode, SemanticType, bool]] | None:
        """Return the written elements of a container literal with their declared types."""
        if node.type in {ASTType.LIST_LITERAL, ASTType.SET_LITERAL, ASTType.ARRAY_LITERAL}:
            if not isinstance(target, (CollectionType, ArrayType)):
                return None
            is_key = node.type == ASTType.SET_LITERAL
            return [(child, target.element, is_key) for child in node.children]
        if node.type == ASTType.MAP_LITERAL and isinstance(target, MapType):
            return [
                slot
                for entry in node.children
                for slot in ((entry.children[0], target.key, True), (entry.children[1], target.value, False))
            ]
        if (
            node.type == ASTType.TUPLE_LITERAL
            and isinstance(target, TupleType)
            and all(child.type != ASTType.SPREAD_EXPRESSION for child in node.children)
        ):
            expected = target.elements[:1] * len(node.children) if target.variadic else target.elements
            return [(child, kind, False) for child, kind in zip(node.children, expected, strict=False)]
        return None

    def _reject_merged_spread(self, node: ASTNode, element: SemanticType) -> None:
        for kind in _components(self._node_type(node)):
            if merges_keys(element, kind):
                self._reject_merged_keys(node, element, kind)

    def _reject_merged_keys(self, node: ASTNode, target: SemanticType, source: SemanticType) -> None:
        self._raise_error(
            f"Converting {source} to {target} can merge different keys",
            node,
            TypeMismatchError,
            code="E0300",
            note="The target cannot hold every source key exactly",
            help="Convert each key with an explicit cast",
        )

    def _restore_converted_operand(self, node: ASTNode) -> None:
        """Undo a conversion before the expression is analyzed again."""
        operand = node.children[0]
        node.type, node.value, node.children = operand.type, operand.value, operand.children
        node.metadata = operand.metadata


__all__ = ["ConversionAnalyzerMixin", "requires_storage_conversion", "stores_elements"]
