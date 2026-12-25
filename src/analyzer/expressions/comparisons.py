"""Operand domains shared by comparison validation and LLVM lowering."""

from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    ArrayType,
    ClassType,
    CollectionType,
    GenericType,
    JunctionType,
    IteratorType,
    MapType,
    MatrixType,
    OptionType,
    ProtocolType,
    RangeType,
    RecordType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    can_assign,
)

MEMBERSHIP_OPERATORS = {"in", "not in"}
IDENTITY_OPERATORS = {"is", "is not"}
SPECIAL_COMPARISONS = MEMBERSHIP_OPERATORS | IDENTITY_OPERATORS
_INTEGERS = {BYTE, INT8, INT32, INT64}
_NUMBERS = _INTEGERS | {FLOAT32, FLOAT64, COMPLEX}
_VALUE_TYPES = _NUMBERS | {BOOL, CHAR, STRING}


def comparison_type(left: SemanticType, right: SemanticType) -> OptionType | UnionType | None:
    """Return the Option or union that both operands of `==` convert to, when one operand fits the other's type."""
    if left == right:
        return None
    for wide, other in ((left, right), (right, left)):
        if isinstance(wide, (OptionType, UnionType)) and can_assign(wide, other):
            return wide
    return None


def _can_compare_element(element: SemanticType, item: SemanticType) -> bool:
    return (
        element == item
        or isinstance(element, UnionType)
        and comparison_type(element, item) is element
        or (element in _NUMBERS and item in _NUMBERS and can_assign(element, item))
        or (isinstance(element, ClassType) and isinstance(item, ClassType) and can_assign(element, item))
        or (isinstance(element, OptionType) and (item == NONE or _can_compare_element(element.inner, item)))
    )


def _membership_candidates(container: SemanticType) -> tuple[tuple[str, SemanticType], ...]:
    if isinstance(container, RangeType):
        return (("range", container.element),)
    if isinstance(container, MapType):
        return (("map_key", container.key),)
    if isinstance(container, ArrayType):
        return (("array", container.element),)
    if isinstance(container, TupleType) and container.variadic and container.elements:
        return (("list", container.elements[0]),)  # A variadic tuple is a frozen list at run time.
    if isinstance(container, CollectionType):
        return ((container.name.split("[", 1)[0], container.element),)
    return ()


def searched_element(container: SemanticType) -> SemanticType | None:
    """Return the type of the values that `in` compares in a builtin container, or in each member of a junction."""
    if isinstance(container, JunctionType):
        elements = {searched_element(member) for member in container.members}
        return elements.pop() if len(elements) == 1 else None
    return next((element for _, element in _membership_candidates(container)), None)


def membership_targets(item: SemanticType, container: SemanticType) -> tuple[tuple[str, SemanticType], ...]:
    """Select the storage types and runtime operations that can compare the needle."""
    if container == STRING:
        return (("string", STRING),) if item == STRING else ()
    if isinstance(container, RangeType) and {item, container.element} <= _INTEGERS:
        return (("range", container.element),)  # Two integers of any size, as the bounds of a range.
    return tuple(
        (kind, element) for kind, element in _membership_candidates(container) if _can_compare_element(element, item)
    )


def protocol_membership_element(
    item: SemanticType, container: SemanticType, provided: tuple[SemanticType, ...] = ()
) -> SemanticType | None:
    """Return the protocol element type a needle converts to, as `contains` converts its argument.

    The needle is a record or class, or has the element protocol in ``provided``: those of its bound or of its type.
    """
    if membership_targets(item, container):
        return None
    candidates = [element for _, element in _membership_candidates(container) if is_protocol_value(element)]
    if isinstance(item, TypeParameterType) or is_protocol_value(item):
        return next((element for element in candidates if element in provided), None)
    base = item.base if isinstance(item, GenericType) else item
    return candidates[0] if candidates and isinstance(base, (RecordType, ClassType)) else None


def is_protocol_value(semantic_type: SemanticType) -> bool:
    """Protocol and row values, including generic protocol applications."""
    return isinstance(semantic_type, ProtocolType) or (
        isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ProtocolType)
    )


def supports_identity(left: SemanticType, right: SemanticType) -> bool:
    if left == NONE or right == NONE:
        return True
    if left == right:
        return (
            left in _VALUE_TYPES
            or isinstance(left, (ArrayType, ClassType, CollectionType, IteratorType, MapType, MatrixType, RangeType))
            or isinstance(left, GenericType)
            and isinstance(left.base, ClassType)
        )
    return (
        isinstance(left, ClassType)
        and isinstance(right, ClassType)
        and (can_assign(left, right) or can_assign(right, left))
    )
