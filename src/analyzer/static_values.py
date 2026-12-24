"""The methods that are called on a type: `default`, `parse`, `lowest`, and `highest`."""

from __future__ import annotations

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
    STRING,
    ArrayType,
    CollectionType,
    FunctionType,
    MapType,
    OptionType,
    ResultType,
    SemanticType,
    TupleType,
)
from src.parser.schema import ASTNode

# The protocol of each method, and how to declare it.
STATIC_METHODS = {
    "default": ("Default", "static fn default() -> Self"),
    "parse": ("Parsable", "static fn parse(text: string) -> Result[Self, string]"),
    "lowest": ("Bounded", "static fn lowest() -> Self"),
    "highest": ("Bounded", "static fn highest() -> Self"),
}
INTEGER_ENDS: dict[SemanticType, tuple[int, int]] = {
    BYTE: (0, 255),
    INT8: (-(2**7), 2**7 - 1),
    INT32: (-(2**31), 2**31 - 1),
    INT64: (-(2**63), 2**63 - 1),
}
_BOUNDED = {*INTEGER_ENDS, FLOAT32, FLOAT64, CHAR}
_PARSED = _BOUNDED | {BOOL, STRING}
# The default of each type as the constant folder reads it, for the condition of a refinement.
ZEROS: dict[SemanticType, bool | int | float | str] = {
    BOOL: False,
    STRING: "",
    FLOAT32: 0.0,
    FLOAT64: 0.0,
    **dict.fromkeys((INT8, INT32, INT64), 0),
}
_SCALARS = _PARSED | {COMPLEX}


def static_signature(kind: SemanticType, name: str) -> FunctionType:
    if name == "parse":
        return FunctionType(name, (STRING,), ResultType(kind, STRING), parameter_names=("text",))
    return FunctionType(name, (), kind, parameter_names=())


def is_empty_by_default(kind: SemanticType) -> bool:
    """Tell whether a type has a default that reads no other type: a number, a text, an empty collection, or `None`."""
    return kind in _SCALARS or isinstance(kind, (CollectionType, MapType, OptionType))


def has_static_value(kind: SemanticType, name: str) -> bool:
    """Tell whether a type that is no refinement has `parse`, `lowest` or `highest`."""
    return kind in (_PARSED if name == "parse" else _BOUNDED)


def default_parts(kind: SemanticType) -> tuple[SemanticType, ...] | None:
    """Return the types whose defaults make that of a tuple or a fixed array, or None for another type."""
    if isinstance(kind, TupleType):
        return None if kind.variadic else kind.elements
    if isinstance(kind, ArrayType):
        return (kind.element,) if kind.length else ()
    return None


def has_declared_default(field: ASTNode) -> bool:
    """Tell whether the declaration of a field gives its default. The parser adds a node without a position."""
    return bool(field.children) and field.children[0].token is not None
