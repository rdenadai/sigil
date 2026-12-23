"""The types inside a type, for generic code of any shape."""

from collections.abc import Iterator

from src.analyzer.types import SemanticType, TypeParameterType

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


def _direct_parts(semantic_type: object) -> Iterator[SemanticType]:
    for attribute in _PARTS:
        nested = getattr(semantic_type, attribute, None)
        for value in nested if isinstance(nested, tuple) else (nested,):
            if isinstance(value, SemanticType):
                yield value


def component_types(semantic_type: object) -> Iterator[object]:
    """Yield a type and every type inside it."""
    pending = [semantic_type]
    while pending:
        current = pending.pop()
        yield current
        pending.extend(_direct_parts(current))


def names_open_parameter(semantic_type: SemanticType) -> bool:
    """Report whether a type still has a type parameter of a call that is being specialized."""
    return any(
        isinstance(part, TypeParameterType) and part.name.startswith("$") for part in component_types(semantic_type)
    )


def too_deep_to_specialize(semantic_type: SemanticType) -> bool:
    """Tell whether a type argument must come from a specialization that grows without end."""
    pending = [(semantic_type, 0)]
    visited = 0
    while pending:
        value, depth = pending.pop()
        visited += 1
        if depth > 32 or visited > _MOST_PARTS:
            return True
        pending.extend((part, depth + 1) for part in _direct_parts(value))
    return False
