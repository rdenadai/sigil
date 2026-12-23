"""Types that empty literals leave open, and the type that arms and elements share."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from functools import reduce

from src.analyzer.type_parts import component_types
from src.analyzer.types import (
    UNKNOWN,
    ArrayType,
    CollectionType,
    GenericType,
    JunctionType,
    MapType,
    OptionType,
    SemanticType,
    TupleType,
    UnionType,
    UnknownType,
    can_assign,
    promote_numeric,
    substitute_type,
)


class OpenType(UnknownType):
    """The element type of an empty literal, until a declaration, another arm, or another element decides it."""

    __slots__ = ()


def is_open(kind: SemanticType) -> bool:
    """Tell whether an empty literal still has to get a type inside ``kind``."""
    # Most types are closed, and the name of a type holds the names of its parts.
    return UNKNOWN.name in kind.name and any(isinstance(part, OpenType) for part in component_types(kind))


def close_type(kind: SemanticType, other: SemanticType) -> SemanticType:
    """Return ``kind`` with its open parts taken from ``other``, where the two have the same shape."""
    return _close_parts(kind, other) if is_open(kind) else kind


def _close_parts(kind: SemanticType, other: SemanticType) -> SemanticType:
    if isinstance(kind, OpenType):
        return other
    if isinstance(kind, CollectionType) and isinstance(other, CollectionType):
        name, other_name = kind.name.split("[", 1)[0], other.name.split("[", 1)[0]
        return CollectionType(name, _close_parts(kind.element, other.element)) if name == other_name else kind
    if isinstance(kind, CollectionType) and isinstance(kind.element, OpenType) and isinstance(other, MapType):
        return other if kind.name.startswith("set[") else kind  # `{}` is written like an empty set
    if isinstance(kind, ArrayType) and isinstance(other, ArrayType):
        return ArrayType(_close_parts(kind.element, other.element), kind.length)
    if isinstance(kind, MapType) and isinstance(other, MapType):
        return MapType(_close_parts(kind.key, other.key), _close_parts(kind.value, other.value))
    if isinstance(kind, TupleType) and isinstance(other, TupleType) and not kind.variadic:
        elements = other.elements[:1] * len(kind.elements) if other.variadic else other.elements
        if len(elements) == len(kind.elements):
            return TupleType(tuple(_close_parts(*pair) for pair in zip(kind.elements, elements, strict=True)))
    if isinstance(kind, GenericType) and isinstance(other, GenericType) and kind.base == other.base:
        pairs = zip(kind.arguments, other.arguments, strict=True)
        return GenericType(kind.base, tuple(_close_parts(*pair) for pair in pairs))
    if isinstance(kind, OptionType):
        return OptionType(_close_parts(kind.inner, other.inner if isinstance(other, OptionType) else other))
    return kind


def open_parameters(kind: SemanticType, names: Iterable[str]) -> SemanticType:
    """Return ``kind`` with the type parameters ``names`` left open."""
    return substitute_type(kind, {name: OpenType("empty literal requires context") for name in names})


def common_type(left: SemanticType, right: SemanticType) -> SemanticType:
    """Return a common type for branches or ``Unknown`` when unavailable."""
    left, right = close_type(left, right), close_type(right, left)
    if isinstance(left, UnknownType):
        return left
    if isinstance(right, UnknownType):
        return right
    if left == right:
        return left
    if isinstance(left, JunctionType) and isinstance(right, JunctionType) and left.mode == right.mode:
        members = tuple(dict.fromkeys((*left.members, *right.members)))
        return JunctionType(left.mode, members)
    if (number := promote_numeric(left, right)) != UNKNOWN:
        return number
    if can_assign(left, right):
        return left
    if can_assign(right, left):
        return right
    return UnionType((left, right))


def common_types(kinds: Sequence[SemanticType]) -> SemanticType:
    """Return the common type of all ``kinds``, whatever their order.

    An open type waits for the closed ones: a union that is still being built may lack the member it needs.
    """
    closed = [kind for kind in kinds if not is_open(kind)]
    waiting: list[SemanticType] = []
    for kind in kinds:
        if not is_open(kind):
            continue
        for index, other in enumerate(waiting):
            merged = close_type(other, kind)
            if merged == close_type(kind, other):
                waiting[index] = merged
                break
        else:
            waiting.append(kind)
    return reduce(common_type, (*closed, *waiting))


__all__ = ["OpenType", "close_type", "common_type", "common_types", "is_open", "open_parameters"]
