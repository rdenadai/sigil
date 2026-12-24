"""The base of every semantic type, and the types that have no parts."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import ClassVar

# A check writes `array[int32, ?]` for an array whose length only a build knows. It is equal to one of any length, so
# a check reports no difference that the build may not find.
_UNKNOWN_LENGTH = ", ?]"
_LENGTH = re.compile(r", (?:\?|\d+)(?=\])")


@dataclass(frozen=True, slots=True, eq=False)
class SemanticType:
    """Base class for analyzer types."""

    # The type without its refinements, for `type Port = int32 where ...`; see src/analyzer/refinements.
    wide: ClassVar[SemanticType | None] = None
    # The refinement that this one narrows further, for `type Small = Port where ...`.
    parent: ClassVar[SemanticType | None] = None

    name: str

    def __str__(self) -> str:
        return self.name

    def __eq__(self, other: object) -> bool:
        if isinstance(other, SemanticType):
            return (
                self.name == other.name
                or (_UNKNOWN_LENGTH in self.name or _UNKNOWN_LENGTH in other.name)
                and _LENGTH.sub("", self.name) == _LENGTH.sub("", other.name)
            )
        if isinstance(other, str):
            return self.name.lower() == other.lower()
        return getattr(other, "name", "").lower() == self.name.lower()

    def __hash__(self) -> int:
        return hash(self.name)


@dataclass(frozen=True, slots=True, eq=False)
class UnknownType(SemanticType):
    reason: str = ""

    def __init__(self, reason: str = "") -> None:
        object.__setattr__(self, "name", "Unknown")
        object.__setattr__(self, "reason", reason)


@dataclass(frozen=True, slots=True, eq=False)
class PrimitiveType(SemanticType):
    pass


@dataclass(frozen=True, slots=True, eq=False)
class TypeParameterType(SemanticType):
    """A type parameter declared by a generic function or class."""


@dataclass(frozen=True, slots=True, eq=False)
class PartType(TypeParameterType):
    """A part of a type that a generic body does not know: `T.element` where a match arm knows that `T` is a list.

    It is a type parameter that no source declares. The type argument of `whole` gives its type.
    """

    whole: SemanticType
    # The attribute of the type that holds the part, or a place in its arguments or elements.
    step: str | int

    def __init__(self, whole: SemanticType, step: str | int) -> None:
        object.__setattr__(self, "name", f"{whole}.{step}")
        object.__setattr__(self, "whole", whole)
        object.__setattr__(self, "step", step)

    def of(self, whole: SemanticType) -> SemanticType:
        """Return this part of another type. One that has no such part gives a part that does not exist."""
        if isinstance(whole, UnknownType):
            return whole
        missing = PartType(whole, self.step)
        if isinstance(self.step, str):
            return getattr(whole, self.step, missing)
        kinds = getattr(whole, "arguments", ()) or getattr(whole, "elements", ())
        return kinds[self.step] if self.step < len(kinds) else missing

    @property
    def exists(self) -> bool:
        """Report whether the whole can still have this part. Code that names one that cannot exist never runs."""
        if isinstance(self.whole, PartType):
            return self.whole.exists
        return isinstance(self.whole, (TypeParameterType, AssociatedType))


@dataclass(frozen=True, slots=True, eq=False)
class AssociatedType(SemanticType):
    """An associated type requirement declared by a protocol."""


@dataclass(frozen=True, slots=True, eq=False)
class CStringType(PrimitiveType):
    """A borrowed, NUL-terminated C string that C code owns; it may be null.

    Checks use ``isinstance``: types compare by name, and a user type may be named ``cstring``.
    """


UNKNOWN = UnknownType()
BOOL = PrimitiveType("bool")
BYTE = PrimitiveType("byte")
INT8 = PrimitiveType("int8")
INT32 = PrimitiveType("int32")
INT64 = PrimitiveType("int64")
FLOAT32 = PrimitiveType("float32")
FLOAT64 = PrimitiveType("float64")
COMPLEX = PrimitiveType("complex")
STRING = PrimitiveType("string")
CHAR = PrimitiveType("char")
NONE = PrimitiveType("none")
ELLIPSIS = PrimitiveType("ellipsis")
OBJECT = PrimitiveType("object")
CALLABLE = PrimitiveType("callable")
CSTRING = CStringType("cstring")
