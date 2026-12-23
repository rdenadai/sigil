"""Type predicates for concrete specialization."""

from src.analyzer.type_parts import component_types
from src.analyzer.types import TypeParameterType


def type_arguments_key(arguments: tuple[object, ...]) -> tuple[tuple[str, str], ...]:
    """Order specializations by their types, not by hashes that change between runs."""
    return tuple((type(argument).__name__, str(argument)) for argument in arguments)


def _contains_type_parameter(semantic_type: object) -> bool:
    return any(isinstance(part, TypeParameterType) for part in component_types(semantic_type))
