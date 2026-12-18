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
    IteratorType,
    MapType,
    OptionType,
    RangeType,
    SemanticType,
    UnionType,
    can_assign,
)

MEMBERSHIP_OPERATORS = {"in", "not in"}
IDENTITY_OPERATORS = {"is", "is not"}
SPECIAL_COMPARISONS = MEMBERSHIP_OPERATORS | IDENTITY_OPERATORS
_NUMBERS = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}
_VALUE_TYPES = _NUMBERS | {BOOL, CHAR, STRING}


def comparison_union(left: SemanticType, right: SemanticType) -> UnionType | None:
    """Return the union both equality operands convert to, when one operand fits the other's union."""
    if left == right:
        return None
    for union, other in ((left, right), (right, left)):
        if isinstance(union, UnionType) and can_assign(union, other):
            return union
    return None


def _can_compare_element(element: SemanticType, item: SemanticType) -> bool:
    return (
        element == item
        or comparison_union(element, item) is element
        or (element in _NUMBERS and item in _NUMBERS and can_assign(element, item))
        or (isinstance(element, OptionType) and (item == NONE or _can_compare_element(element.inner, item)))
    )


def membership_targets(item: SemanticType, container: SemanticType) -> tuple[tuple[str, SemanticType], ...]:
    """Select the storage types and runtime operations that can compare the needle."""
    if container == STRING:
        return (("string", STRING),) if item == STRING else ()
    candidates: tuple[tuple[str, SemanticType], ...]
    if isinstance(container, RangeType):
        candidates = (("range", container.element),)
    elif isinstance(container, MapType):
        candidates = (("map_key", container.key), ("map_value", container.value))
    elif isinstance(container, ArrayType):
        candidates = (("array", container.element),)
    elif isinstance(container, CollectionType):
        candidates = ((container.name.split("[", 1)[0], container.element),)
    else:
        return ()
    return tuple((kind, element) for kind, element in candidates if _can_compare_element(element, item))


def supports_identity(left: SemanticType, right: SemanticType) -> bool:
    if left == NONE or right == NONE:
        return True
    if left == right:
        return (
            left in _VALUE_TYPES
            or isinstance(left, (ArrayType, ClassType, CollectionType, IteratorType, MapType, RangeType))
            or isinstance(left, GenericType)
            and isinstance(left.base, ClassType)
        )
    return (
        isinstance(left, ClassType)
        and isinstance(right, ClassType)
        and (can_assign(left, right) or can_assign(right, left))
    )
