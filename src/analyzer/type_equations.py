"""First-order unification: which type parameters make the result type of a variant equal to the type of a subject.

See the section Unification of docs/proposals/050-gadts.md.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator
from dataclasses import dataclass, field, fields

from src.analyzer.type_parts import component_types
from src.analyzer.types import (
    ArrayType,
    AssociatedType,
    FunctionType,
    JunctionType,
    PartType,
    SemanticType,
    TypeParameterType,
    UnionType,
    UnknownType,
    substitute_type,
)

Types = dict[str, SemanticType]
# No source and no other part of the compiler has a name with this mark.
_FRESH = "?"


@dataclass(slots=True)
class Solution:
    """What the parameters of a variant and those of its subject are, in a value of the variant."""

    # The type of each parameter of the variant that the subject decides.
    parameters: Types = field(default_factory=dict)
    # What each type parameter in the subject must be.
    equalities: Types = field(default_factory=dict)
    # The parameters of the variant for which the subject has only a part of one of its own.
    parts: dict[str, str] = field(default_factory=dict)
    # The argument of the subject and of the result type at each place, which must be the same type.
    needs: tuple[tuple[SemanticType, SemanticType], ...] = ()


def is_ambiguous(kind: SemanticType) -> bool:
    """Tell whether two choices of the type parameters inside a type can give the same type."""
    if isinstance(kind, (AssociatedType, UnknownType)):
        return True
    return isinstance(kind, (FunctionType, JunctionType, UnionType)) and any(
        isinstance(part, (TypeParameterType, AssociatedType, UnknownType)) for part in component_types(kind)
    )


def _children(kind: SemanticType) -> Iterator[tuple[str | int, SemanticType]]:
    """Yield the types that a type is made of, each with its place in it, as `PartType` names it."""
    for item in fields(kind):
        value = getattr(kind, item.name)
        if isinstance(value, SemanticType):
            yield item.name, value
        elif item.name in {"arguments", "elements"}:
            yield from enumerate(value)


def _same_shape(left: SemanticType, right: SemanticType) -> bool:
    """Tell whether two types can only differ in the types that they are made of."""
    if type(left) is not type(right) or left.name.split("[")[0] != right.name.split("[")[0]:
        return False
    if getattr(left, "variadic", False) != getattr(right, "variadic", False):
        return False
    if isinstance(left, (FunctionType, JunctionType, UnionType)):
        return False  # Without type parameters, two of them are the same type or they are not.
    if not isinstance(left, ArrayType) or not isinstance(right, ArrayType):
        return True
    return left.length == right.length or "?" in left.name + right.name


def _fresh_names(kind: SemanticType) -> list[str]:
    return [
        part.name for part in component_types(kind) if isinstance(part, TypeParameterType) and part.name[0] == _FRESH
    ]


def solve(
    names: tuple[str, ...],
    results: tuple[SemanticType, ...],
    arguments: tuple[SemanticType, ...],
    shared: Collection[str] = (),
) -> Solution | None:
    """Make each result equal to the argument at its place, or return None when no types can.

    `names` are the type parameters in the results. Of two parameters in the arguments, one that is not in `shared`
    gets the type of the other.
    """
    fresh: Types = {name: TypeParameterType(_FRESH + name) for name in names}
    renamed = tuple(substitute_type(result, fresh) for result in results)
    found: Types = {}
    parts: dict[str, str] = {}

    def bind(variable: SemanticType, kind: SemanticType) -> None:
        for name, known in found.items():
            found[name] = substitute_type(known, {variable.name: kind})
        found[variable.name] = kind

    def name_parts(whole: SemanticType, kind: SemanticType) -> SemanticType:
        """Call each parameter of the variant that is still open in `kind` a part of `whole`."""
        pending = [(whole, kind)]
        while pending:
            place, form = pending.pop()
            if isinstance(form, TypeParameterType):
                if form.name[0] == _FRESH and form.name not in found:
                    parts[place.name] = form.name[1:]
                    bind(form, place)
                continue
            if not is_ambiguous(form):
                pending.extend((PartType(place, step), child) for step, child in reversed([*_children(form)]))
        return substitute_type(kind, found)

    def rank(kind: SemanticType) -> int:
        """Order the parameters by which gets the type of the other; 0 is for a type that is none."""
        if not isinstance(kind, TypeParameterType):
            return 0
        if kind.name[0] == _FRESH:
            return 4
        return 3 if isinstance(kind, PartType) else 1 if kind.name in shared else 2

    pending = [*zip(renamed, arguments, strict=True)][::-1]
    while pending:
        left, right = (substitute_type(kind, found) for kind in pending.pop())
        if left == right:
            continue
        if rank(left) > rank(right):
            left, right = right, left
        if rank(right):
            if any(part == right for part in component_types(left)):
                if any(map(is_ambiguous, component_types(left))):  # type: ignore[arg-type]
                    continue
                return None
            if isinstance(left, UnknownType) and rank(right) < 4:
                continue
            bind(right, left if rank(right) == 4 else name_parts(right, left))
        elif is_ambiguous(left) or is_ambiguous(right):
            for whole, form in ((left, right), (right, left)):
                if _fresh_names(form):
                    name_parts(whole, form)
        elif _same_shape(left, right):
            ones, others = dict(_children(left)), dict(_children(right))
            if not ones or ones.keys() != others.keys():  # Two tuples can have different lengths.
                return None
            pending.extend((ones[step], others[step]) for step in reversed(ones))
        else:
            return None
    return Solution(
        {name: found[_FRESH + name] for name in names if _FRESH + name in found},
        {name: kind for name, kind in found.items() if name[0] != _FRESH},
        parts,
        tuple((argument, substitute_type(result, found)) for argument, result in zip(arguments, renamed, strict=True)),
    )


__all__ = ["Solution", "is_ambiguous", "solve"]
