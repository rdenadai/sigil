"""The types inside a type, for generic code of any shape."""

from collections.abc import Iterator
from functools import cache
from typing import Any

from src.analyzer.types import (
    NONE,
    TO_BASE,
    JunctionType,
    OptionType,
    SemanticType,
    TypeParameterType,
    UnionType,
    JSON_NAME,
    substitute_type,
)
from src.parser.schema import ASTNode, ASTType

_PARTS = (
    "instance",
    "parameters",
    "returns",
    "inner",
    "success",
    "error",
    "element",
    "key",
    "value",
    "result",
    "target",
    "base",
    "arguments",
    "elements",
    "members",
)
# A type can double at each step before it gets deep, as in `Pair[Pair[T, T], Pair[T, T]]`.
_MOST_PARTS = 2_000


@cache
def _part_names(kind: type) -> tuple[str, ...]:
    """The names of _PARTS that a class of types has. Each of them has slots, so its objects have no others."""
    return tuple(name for name in _PARTS if hasattr(kind, name))


def direct_parts(semantic_type: object) -> Iterator[SemanticType]:
    """Yield the types that a type is made of. `Json` has none here: it contains itself, and no type of a program."""
    kind: Any = type(semantic_type)
    for attribute in _part_names(kind):
        nested = getattr(semantic_type, attribute)
        for value in nested if isinstance(nested, tuple) else (nested,):
            if isinstance(value, SemanticType) and semantic_type.name != JSON_NAME:  # type: ignore[attr-defined]
                yield value
    for _, bound in getattr(semantic_type, "associated_bindings", ()):
        yield bound


def component_types(semantic_type: object) -> Iterator[object]:
    """Yield a type and every type inside it."""
    pending = [semantic_type]
    while pending:
        current = pending.pop()
        yield current
        pending.extend(direct_parts(current))


def arm_is_live(arm: ASTNode, bindings: dict[str, SemanticType]) -> bool:
    """Tell whether a specialization with these type arguments can run a match arm, or an alternative of its pattern.

    A variant with a result type needs pairs of types to be the same; see src/analyzer/enums/equalities.py. A
    refinement counts as its base, since the compiled program has one specialization for both.
    """
    return _hold(arm.metadata.get("needs", ()), bindings)


def _hold(needs: tuple, bindings: dict[str, SemanticType]) -> bool:
    for need in needs:
        if isinstance(need, list):  # The needs of each alternative.
            if not any(_hold(alternative, bindings) for alternative in need):
                return False
            continue
        actual, required = (substitute_type(kind, bindings) for kind in need)
        if any(isinstance(part, TypeParameterType) for part in component_types(actual)):
            continue  # Only a specialization decides it.
        if substitute_type(actual, TO_BASE) != substitute_type(required, TO_BASE):
            return False
    return True


def live_arms(node: ASTNode, bindings: dict[str, SemanticType]) -> list[ASTNode]:
    """Return the children of a node, for a match without the arms that a specialization never runs."""
    if node.type not in {ASTType.MATCH_EXPRESSION, ASTType.MATCH_STATEMENT}:
        return node.children
    return [arm for arm in node.children if arm_is_live(arm, bindings)]


def holds_refinement(kind: SemanticType) -> bool:
    """Tell whether a type is a refinement type, or has one inside it."""
    return any(getattr(part, "wide", None) is not None for part in component_types(kind))


def without_member_refinements(junction: JunctionType) -> JunctionType:
    """Return the junction whose members an operation reads: a `Port` is an `int32` there."""
    members = tuple(
        without_member_refinements(member) if isinstance(member, JunctionType) else member.wide or member
        for member in junction.members
    )
    same = all(new is old for new, old in zip(members, junction.members, strict=True))
    return junction if same else JunctionType(junction.mode, members)


def too_deep_to_specialize(semantic_type: SemanticType) -> bool:
    """Tell whether a type argument must come from a specialization that grows without end."""
    pending = [(semantic_type, 0)]
    visited = 0
    while pending:
        value, depth = pending.pop()
        visited += 1
        if depth > 32 or visited > _MOST_PARTS:
            return True
        pending.extend((part, depth + 1) for part in direct_parts(value))
    return False


def subject_members(subject: SemanticType) -> tuple[SemanticType, ...] | None:
    """Return the members a type pattern or type test selects from; ``NONE`` stands for absence."""
    if isinstance(subject, UnionType):
        return subject.members
    if isinstance(subject, OptionType):
        inner = subject.inner
        return (NONE, *(inner.members if isinstance(inner, UnionType) else (inner,)))
    return None
