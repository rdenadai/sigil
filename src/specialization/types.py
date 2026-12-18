"""Type predicates for concrete specialization."""

from src.analyzer.types import SemanticType, TypeParameterType


def type_arguments_key(arguments: tuple[object, ...]) -> tuple[tuple[str, str], ...]:
    """Order specializations by their types, not by hashes that change between runs."""
    return tuple((type(argument).__name__, str(argument)) for argument in arguments)


def _contains_type_parameter(semantic_type: object) -> bool:
    if isinstance(semantic_type, TypeParameterType):
        return True
    for attribute in (
        "instance",
        "parameters",
        "returns",
        "inner",
        "success",
        "error",
        "element",
        "key",
        "value",
        "arguments",
        "elements",
        "members",
    ):
        nested = getattr(semantic_type, attribute, None)
        values = nested if isinstance(nested, tuple) else (nested,)
        if any(_contains_type_parameter(value) for value in values if value is not None):
            return True
    return False


def _generic_specialization_too_deep(semantic_type: SemanticType) -> bool:
    pending = [(semantic_type, 0)]
    while pending:
        value, depth = pending.pop()
        if depth > 32:
            return True
        for attribute in (
            "inner",
            "success",
            "error",
            "element",
            "key",
            "value",
            "instance",
            "arguments",
            "elements",
            "members",
            "parameters",
            "returns",
        ):
            nested = getattr(value, attribute, None)
            if isinstance(nested, SemanticType):
                pending.append((nested, depth + 1))
            elif isinstance(nested, tuple):
                pending.extend((item, depth + 1) for item in nested if isinstance(item, SemanticType))
    return False
