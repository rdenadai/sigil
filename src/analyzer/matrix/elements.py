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


def matrix_element_problem(element: SemanticType) -> str | None:
    """Say why a matrix cannot hold a type, or return None. A type parameter is checked once it is known."""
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


def nested_matrix_problem(element: SemanticType, source: SemanticType, *, rows: bool) -> tuple[str, str] | None:
    """Say why nested values of type ``source`` cannot fill a matrix, with its help, or return None.

    The program checks each integer while it runs, because the values come from outside: one that the element type
    cannot hold gives an `Err`.
    """
    depth, leaf = 0, source
    while isinstance(leaf, CollectionType) and leaf.name.startswith("list["):
        depth, leaf = depth + 1, leaf.element
    if isinstance(leaf, (TypeParameterType, AssociatedType, UnknownType)):
        return None
    if depth == 0 or rows and depth < 2:
        shape = "a list of rows" if rows else "nested lists"
        return f"expects {shape}, not {source}", "Pass a value such as `[[1, 2], [3, 4]]`"
    if rows and depth > 2:
        return f"expects rows of numbers, not {source}", "Use `matrix.from_nested` for more than two dimensions"
    if (
        leaf == element
        or leaf in {BYTE, INT8, INT32, INT64}
        and element not in {BOOL}
        or (element, leaf) == (FLOAT64, FLOAT32)
    ):
        return None
    if matrix_element_problem(leaf) is not None:
        return f"cannot read values of type {leaf}", f"Convert them first, as in `{element}(value)`"
    return f"cannot convert {leaf} values to {element}", f"Convert them first, or ask for a matrix of {leaf}"
