"""The types inside a type, for generic code of any shape."""

from collections.abc import Iterator

from src.analyzer.types import SemanticType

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
# A type can double at each step without getting deep first, as in `Pair[Pair[T, T], Pair[T, T]]`.
_LONGEST_TYPE_NAME = 16_384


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


def too_deep_to_specialize(semantic_type: SemanticType) -> bool:
    """Tell whether a type argument must come from a specialization that grows without end."""
    if len(semantic_type.name) > _LONGEST_TYPE_NAME:
        return True
    pending = [(semantic_type, 0)]
    while pending:
        value, depth = pending.pop()
        if depth > 32:
            return True
        pending.extend((part, depth + 1) for part in _direct_parts(value))
    return False
