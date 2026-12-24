"""The types inside a type, for generic code of any shape."""

from collections.abc import Iterator

from src.analyzer.types import NONE, JunctionType, OptionType, SemanticType, UnionType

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


def direct_parts(semantic_type: object) -> Iterator[SemanticType]:
    for attribute in _PARTS:
        nested = getattr(semantic_type, attribute, None)
        for value in nested if isinstance(nested, tuple) else (nested,):
            if isinstance(value, SemanticType):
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
