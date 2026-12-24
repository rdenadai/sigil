"""The type of `type Port = int32 where 1 <= value <= 65535`.

A refined type is a subclass of its base type, so a stage that reads the kind or the parts of a type needs no rule for
it. The analyzer keeps it apart by its name: only a check makes a value of it. `erase` ends that difference, since the
compiled program has one representation for both.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import Any

from src.analyzer.types import (
    CALLABLE,
    COMPLEX,
    NONE,
    OBJECT,
    GenericType,
    PrimitiveType,
    RecordType,
    SemanticType,
    TupleType,
)
from src.comptime.values import VALUE
from src.parser.schema import ASTNode


class _Refined:
    __slots__ = ()
    wide: SemanticType

    def __hash__(self) -> int:
        # `erase` changes the name, and tables that have the type as a key stay correct.
        return hash(self.wide)


@dataclass(frozen=True, slots=True, eq=False)
class RefinedPrimitive(_Refined, PrimitiveType):
    wide: SemanticType = field(init=False)  # type: ignore[misc]
    parent: SemanticType | None = field(init=False)  # type: ignore[misc]
    symbol: Any = field(init=False, repr=False)


@dataclass(frozen=True, slots=True, eq=False)
class RefinedRecord(_Refined, RecordType):
    wide: SemanticType = field(init=False)  # type: ignore[misc]
    parent: SemanticType | None = field(init=False)  # type: ignore[misc]
    symbol: Any = field(init=False, repr=False)


@dataclass(frozen=True, slots=True, eq=False)
class RefinedGeneric(_Refined, GenericType):
    wide: SemanticType = field(init=False)  # type: ignore[misc]
    parent: SemanticType | None = field(init=False)  # type: ignore[misc]
    symbol: Any = field(init=False, repr=False)


@dataclass(frozen=True, slots=True, eq=False)
class RefinedTuple(_Refined, TupleType):
    wide: SemanticType = field(init=False)  # type: ignore[misc]
    parent: SemanticType | None = field(init=False)  # type: ignore[misc]
    symbol: Any = field(init=False, repr=False)


_KINDS: dict[type, type] = {
    PrimitiveType: RefinedPrimitive,
    RecordType: RefinedRecord,
    GenericType: RefinedGeneric,
    TupleType: RefinedTuple,
}


@dataclass(slots=True)
class UncheckedLiteral:
    """A literal in a place of a refined type whose condition the analyzer could not decide."""

    node: ASTNode  # The call of the check, which stands for the literal.
    literal: ASTNode
    symbol: Any
    # The value when it is a number, a bool or a string.
    value: Any

    @property
    def key(self) -> tuple[str, str]:
        # A record or a tuple of `comptime` has its value only here.
        whole = self.literal.metadata.get(VALUE) or self.literal.value
        return self.symbol.codegen_name, f"{self.literal.type} {self.value!r} {whole}"


def refined_type(name: str, base: SemanticType) -> SemanticType | None:
    """Return the refined type of this name, or None when no refinement can have this base."""
    if changing_part(base) is not None:
        return None
    wide = base.wide or base
    kind = _KINDS[type(wide)]
    made: SemanticType = object.__new__(kind)
    for part in fields(wide):
        object.__setattr__(made, part.name, getattr(wide, part.name))
    object.__setattr__(made, "name", name)
    object.__setattr__(made, "wide", wide)
    object.__setattr__(made, "parent", base if base.wide is not None else None)
    return made


def changing_part(kind: SemanticType) -> SemanticType | None:
    """Return the part of a base type whose values can change after a check, or that has no rule here."""
    kind = kind.wide or kind
    if type(kind) is TupleType:
        return next(filter(None, map(changing_part, kind.elements)), None)
    return None if type(kind) in _KINDS and kind not in {COMPLEX, NONE, CALLABLE, OBJECT} else kind


def erase(kind: SemanticType) -> None:
    """Make a refined type equal to its base, for the stages after the analysis."""
    assert kind.wide is not None
    object.__setattr__(kind, "name", kind.wide.name)


__all__ = ["UncheckedLiteral", "changing_part", "erase", "refined_type"]
