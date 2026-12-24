"""What the built-in types give when a program iterates over them."""

from src.analyzer.types import (
    CHAR,
    STRING,
    ArrayType,
    CollectionType,
    EntryType,
    IteratorType,
    MapType,
    RangeType,
    SemanticType,
    TupleType,
)

# The names that a call of `contains` gives to the operands of `in`, which are evaluated before it.
CONTAINER, NEEDLE = "$container", "$needle"


def iterated_element(kind: SemanticType, method: str = "iter") -> SemanticType | None:
    """Return the type of the values that `iter(x)` or `reversed(x)` gives for a built-in type."""
    if isinstance(kind, TupleType):
        return kind.elements[0] if kind.variadic and kind.elements and not isinstance(kind, EntryType) else None
    if isinstance(kind, CollectionType):
        return kind.element if kind.name.startswith("list[" if method == "reversed" else ("list[", "set[")) else None
    if isinstance(kind, (ArrayType, RangeType)):
        return kind.element
    if kind == STRING:
        return CHAR
    if method == "reversed":
        return None
    if isinstance(kind, MapType):
        return EntryType(kind.key, kind.value)
    return kind.element if isinstance(kind, IteratorType) else None


def as_list(kind: SemanticType) -> SemanticType:
    """A variadic tuple is a frozen list at run time, so its `get` and `contains` are those of a list."""
    element = iterated_element(kind) if isinstance(kind, TupleType) else None
    return CollectionType("list", element) if element is not None else kind
