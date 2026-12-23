"""Types that empty literals leave open, and the type that arms and elements share."""

from __future__ import annotations

from src.analyzer.types import (
    UNKNOWN,
    ArrayType,
    CollectionType,
    JunctionType,
    MapType,
    OptionType,
    SemanticType,
    TupleType,
    UnionType,
    UnknownType,
    can_assign,
    promote_numeric,
)


class OpenType(UnknownType):
    """The element type of an empty literal, until a declaration, another arm, or another element decides it."""

    __slots__ = ()


def is_open(kind: SemanticType) -> bool:
    """Tell whether an empty literal still has to get a type inside ``kind``."""
    if isinstance(kind, (CollectionType, ArrayType)):
        return is_open(kind.element)
    if isinstance(kind, MapType):
        return is_open(kind.key) or is_open(kind.value)
    if isinstance(kind, OptionType):
        return is_open(kind.inner)
    if isinstance(kind, TupleType):
        return any(map(is_open, kind.elements))
    if isinstance(kind, UnionType):
        return any(map(is_open, kind.members))
    return isinstance(kind, OpenType)


def close_type(kind: SemanticType, other: SemanticType) -> SemanticType:
    """Return ``kind`` with its open parts taken from ``other``, where the two have the same shape."""
    if not is_open(kind):
        return kind
    if isinstance(kind, OpenType):
        return other
    if isinstance(kind, CollectionType) and isinstance(other, CollectionType):
        name, other_name = kind.name.split("[", 1)[0], other.name.split("[", 1)[0]
        return CollectionType(name, close_type(kind.element, other.element)) if name == other_name else kind
    if isinstance(kind, CollectionType) and isinstance(kind.element, OpenType) and isinstance(other, MapType):
        return other if kind.name.startswith("set[") else kind  # `{}` is written like an empty set
    if isinstance(kind, ArrayType) and isinstance(other, ArrayType):
        return ArrayType(close_type(kind.element, other.element), kind.length)
    if isinstance(kind, MapType) and isinstance(other, MapType):
        return MapType(close_type(kind.key, other.key), close_type(kind.value, other.value))
    if isinstance(kind, TupleType) and isinstance(other, TupleType) and not kind.variadic:
        elements = other.elements[:1] * len(kind.elements) if other.variadic else other.elements
        if len(elements) == len(kind.elements):
            return TupleType(tuple(close_type(*pair) for pair in zip(kind.elements, elements, strict=True)))
    if isinstance(kind, OptionType):
        return OptionType(close_type(kind.inner, other.inner if isinstance(other, OptionType) else other))
    return kind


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


__all__ = ["OpenType", "close_type", "common_type", "is_open"]
