"""Which types a matrix holds, and which values convert into them without loss."""

from __future__ import annotations

from src.analyzer.types import (
    BOOL,
    BYTE,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    MATRIX_ELEMENTS,
    ArrayType,
    AssociatedType,
    CollectionType,
    MatrixType,
    OptionType,
    SemanticType,
    TypeParameterType,
    UnionType,
    UnknownType,
    can_assign,
)

# Assignments that ordinary code allows, although the floating type cannot hold every such integer.
_ROUNDING = {(FLOAT32, INT32), (FLOAT32, INT64), (FLOAT64, INT64)}


def matrix_element_problem(element: SemanticType, module: str = "") -> str | None:
    """Say why a matrix cannot hold a type, or return None. A type parameter is checked once it is known.

    Byte matrices exist only in the compiler written in Sigil. The standard modules name them, so they may here.
    """
    if element == BYTE and module.startswith("std."):
        return None
    if element in MATRIX_ELEMENTS or isinstance(element, (TypeParameterType, AssociatedType, UnknownType)):
        return None
    return f"A matrix holds {', '.join(map(str, MATRIX_ELEMENTS[:-1]))} or {MATRIX_ELEMENTS[-1]}, not {element}"


def matrix_element_context(expected: SemanticType | None) -> SemanticType | None:
    """Return the element type that an expected type gives to a matrix, or None when it names no single matrix."""
    while isinstance(expected, OptionType):
        expected = expected.inner
    if isinstance(expected, UnionType):
        members = [member for member in expected.members if isinstance(member, MatrixType)]
        expected = members[0] if len(members) == 1 else None
    return expected.element if isinstance(expected, MatrixType) else None


def unsafe_matrix_element(element: SemanticType, source: SemanticType) -> str | None:
    """Return the help for a value that an element of type ``element`` cannot hold, or None when it always can."""
    if source == element:
        return None
    if source not in MATRIX_ELEMENTS or element not in MATRIX_ELEMENTS:
        return f"Give a value of type {element}" if not can_assign(element, source) else None
    if can_assign(element, source) and (element, source) not in _ROUNDING:
        return None
    return f"Convert it explicitly, as in `{element}(value)`, or choose another element type"


def split_nested(kind: SemanticType) -> tuple[list[ArrayType | CollectionType], SemanticType]:
    """Return the lists and arrays that hold one value, from the outside in, and the type of the value."""
    levels: list[ArrayType | CollectionType] = []
    while isinstance(kind, ArrayType) or isinstance(kind, CollectionType) and kind.name.startswith("list["):
        levels.append(kind)
        kind = kind.element
    return levels, kind


# What each function reads: how many lists or arrays hold one value, what to call them, and an example.
_SOURCES = {
    "from_list": (1, "a list of numbers", "[1, 2, 3]"),
    "from_array": (1, "an array of numbers", "![1, 2, 3]"),
    "from_flat": (1, "one list or array of numbers", "[1, 2, 3, 4]"),
    "from_rows": (2, "rows of numbers", "[[1, 2], [3, 4]]"),
    "from_nested": (0, "nested lists or arrays", "[[1, 2], [3, 4]]"),
}


def matrix_source_problem(name: str, element: SemanticType, source: SemanticType) -> tuple[str, str] | None:
    """Say why values of type ``source`` cannot fill a matrix, with the help for it, or return None.

    The program checks each integer while it runs, because the values come from outside: one that the element type
    cannot hold gives an `Err`.
    """
    levels, leaf = split_nested(source)
    if isinstance(leaf, (TypeParameterType, AssociatedType, UnknownType)):
        return None
    depth, wanted, example = _SOURCES[name]
    if (
        not levels
        or depth not in {0, len(levels)}
        or name == "from_list"
        and isinstance(source, ArrayType)
        or name == "from_array"
        and not isinstance(source, ArrayType)
    ):
        other = "from_nested" if len(levels) > 1 else "from_array" if isinstance(source, ArrayType) else "from_list"
        help_text = f"Use `matrix.{other}` for this value" if levels else f"Pass a value such as `{example}`"
        return f"expects {wanted}, not {source}", help_text
    if (
        leaf == element
        or leaf in {BYTE, INT8, INT32, INT64}
        and element != BOOL
        or (element, leaf) == (FLOAT64, FLOAT32)
    ):
        return None
    if matrix_element_problem(leaf) is not None:
        return f"cannot read values of type {leaf}", f"Convert them first, as in `{element}(value)`"
    return f"cannot convert {leaf} values to {element}", f"Convert them first, or ask for a matrix of {leaf}"


def matrix_quotient_element(element: SemanticType) -> SemanticType:
    """Return the element type of `/`: integers give `float64`."""
    return element if element in {FLOAT32, FLOAT64} else FLOAT64
