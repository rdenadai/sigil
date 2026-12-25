"""Types that empty literals leave open, and the type that arms and elements share."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from functools import reduce

from src.analyzer.type_parts import component_types
from src.analyzer.types import (
    FLOAT32,
    FLOAT64,
    INT32,
    INT64,
    UNKNOWN,
    ArrayType,
    CollectionType,
    EnumType,
    GenericType,
    JunctionType,
    MapType,
    OptionType,
    ResultType,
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
    if isinstance(kind, EnumType) and isinstance(other, EnumType) and kind.symbol is other.symbol:
        pairs = zip(kind.arguments, other.arguments, strict=True)
        return kind.symbol.applied(tuple(_close_parts(*pair) for pair in pairs))
    if isinstance(kind, GenericType) and isinstance(other, GenericType) and kind.base == other.base:
        pairs = zip(kind.arguments, other.arguments, strict=True)
        return GenericType(kind.base, tuple(_close_parts(*pair) for pair in pairs))
    if isinstance(kind, ResultType) and isinstance(other, ResultType):
        return ResultType(_close_parts(kind.success, other.success), _close_parts(kind.error, other.error))
    if isinstance(kind, OptionType):
        return OptionType(_close_parts(kind.inner, other.inner if isinstance(other, OptionType) else other))
    return kind


def open_parameters(kind: SemanticType, names: Iterable[str]) -> SemanticType:
    """Return ``kind`` with the type parameters ``names`` left open."""
    return substitute_type(kind, {name: OpenType("empty literal requires context") for name in names})


def common_type(left: SemanticType, right: SemanticType) -> SemanticType:
    """Return a common type for branches or ``Unknown`` when unavailable."""
    return _join_closed((close_type(left, right), close_type(right, left)))


def common_types(kinds: Sequence[SemanticType]) -> SemanticType:
    """Return the common type of all ``kinds``, whatever their order.

    An open type waits for the closed ones: a union that is still being built may lack the member it needs.
    """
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
    closed = [kind for kind in kinds if not is_open(kind)]
    return reduce(common_type, waiting, _join_closed(closed)) if closed else reduce(common_type, waiting)


# A float does not hold every value of these integers, so a union keeps both.
_ROUNDED = {(INT32, FLOAT32), (INT64, FLOAT64)}


def _rounds(kind: SemanticType, other: SemanticType) -> bool:
    """Tell whether an integer in ``kind`` can lose digits in the place that ``other`` has for it."""
    if kind == other:
        return False
    if isinstance(other, OptionType):
        return _rounds(kind.inner if isinstance(kind, OptionType) else kind, other.inner)
    if isinstance(kind, (CollectionType, ArrayType)) and isinstance(other, (CollectionType, ArrayType)):
        return _rounds(kind.element, other.element)
    if isinstance(kind, MapType) and isinstance(other, MapType):
        return _rounds(kind.key, other.key) or _rounds(kind.value, other.value)
    if isinstance(kind, TupleType) and isinstance(other, TupleType):
        places = other.elements * len(kind.elements) if other.variadic else other.elements
        return any(map(_rounds, kind.elements, places))
    return (kind, other) in _ROUNDED


def _converts(kind: SemanticType, others: Sequence[SemanticType]) -> bool:
    """Tell whether a value of ``kind`` can become one of ``others``, and still be the same value."""
    known = [part for other in others for part in (other.members if isinstance(other, UnionType) else (other,))]
    # Any list converts to the list of an empty literal, which would lose what is known about its elements.
    known = [part for part in known if not is_open(part)]
    if is_open(kind):
        return sum(can_assign(part, close_type(kind, part)) for part in known) == 1
    if isinstance(kind, UnionType):
        return all(_converts(member, known) for member in kind.members)
    known = [part for part in known if not _rounds(kind, part)]
    return bool(known) and can_assign(UnionType(tuple(known)), kind)


def _join_closed(kinds: Sequence[SemanticType]) -> SemanticType:
    """Join numbers into the widest one; otherwise drop each kind that converts to another, and unite the rest."""
    unknown = next((kind for kind in kinds if isinstance(kind, UnknownType)), None)
    if unknown is not None:
        return unknown
    number = reduce(promote_numeric, kinds)
    if number != UNKNOWN:
        return number
    joined: list[SemanticType] = []
    for kind in dict.fromkeys(kinds):
        for index, other in enumerate(joined):
            if isinstance(kind, JunctionType) and isinstance(other, JunctionType) and kind.mode == other.mode:
                joined[index] = JunctionType(kind.mode, tuple(dict.fromkeys((*other.members, *kind.members))))
                break
        else:
            joined.append(kind)
    # Unions first and by name: the kinds that are their members must still be there, and no order may show.
    unions = sorted((kind for kind in joined if isinstance(kind, UnionType)), key=str)
    for kind in (*unions, *(kind for kind in reversed(joined) if not isinstance(kind, UnionType))):
        others = [other for other in joined if other is not kind]
        if _converts(kind, others):
            joined = others
    return joined[0] if len(joined) == 1 else UnionType(tuple(joined))


__all__ = ["OpenType", "close_type", "common_type", "common_types", "is_open", "open_parameters"]
