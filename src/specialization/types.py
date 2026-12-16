"""Type substitution and type predicates for specialization."""

from src.analyzer.types import (
    ArrayType,
    AssociatedType,
    ClassValueType,
    CollectionType,
    EntryType,
    FunctionType,
    GenericType,
    IteratorType,
    JunctionType,
    MapType,
    OptionType,
    RangeType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
)


def substitute_type(semantic_type: SemanticType, substitutions: dict[str, SemanticType]) -> SemanticType:
    if isinstance(semantic_type, (TypeParameterType, AssociatedType)):
        return substitutions.get(semantic_type.name, semantic_type)
    if isinstance(semantic_type, ClassValueType):
        return ClassValueType(substitute_type(semantic_type.instance, substitutions))
    if isinstance(semantic_type, ArrayType):
        return ArrayType(substitute_type(semantic_type.element, substitutions), semantic_type.length)
    if isinstance(semantic_type, CollectionType):
        return CollectionType(
            semantic_type.name.split("[", 1)[0],
            substitute_type(semantic_type.element, substitutions),
        )
    if isinstance(semantic_type, MapType):
        return MapType(
            substitute_type(semantic_type.key, substitutions),
            substitute_type(semantic_type.value, substitutions),
        )
    if isinstance(semantic_type, JunctionType):
        return JunctionType(
            semantic_type.mode,
            tuple(substitute_type(member, substitutions) for member in semantic_type.members),
        )
    if isinstance(semantic_type, OptionType):
        return OptionType(substitute_type(semantic_type.inner, substitutions))
    if isinstance(semantic_type, ResultType):
        return ResultType(
            substitute_type(semantic_type.success, substitutions),
            substitute_type(semantic_type.error, substitutions),
        )
    if isinstance(semantic_type, IteratorType):
        return IteratorType(substitute_type(semantic_type.element, substitutions))
    if isinstance(semantic_type, EntryType):
        return EntryType(
            substitute_type(semantic_type.elements[0], substitutions),
            substitute_type(semantic_type.elements[1], substitutions),
        )
    if isinstance(semantic_type, TupleType):
        return TupleType(
            tuple(substitute_type(item, substitutions) for item in semantic_type.elements),
            semantic_type.variadic,
        )
    if isinstance(semantic_type, RangeType):
        return RangeType(substitute_type(semantic_type.element, substitutions), semantic_type.inclusive)
    if isinstance(semantic_type, UnionType):
        return UnionType(tuple(substitute_type(item, substitutions) for item in semantic_type.members))
    if isinstance(semantic_type, FunctionType):
        return FunctionType(
            semantic_type.name,
            tuple(substitute_type(item, substitutions) for item in semantic_type.parameters),
            substitute_type(semantic_type.returns, substitutions),
            semantic_type.parameter_names,
            semantic_type.defaults,
            semantic_type.effects,
            semantic_type.default_effects,
        )
    if isinstance(semantic_type, GenericType):
        return GenericType(
            semantic_type.base,
            tuple(substitute_type(argument, substitutions) for argument in semantic_type.arguments),
            tuple((name, substitute_type(value, substitutions)) for name, value in semantic_type.associated_bindings),
        )
    return semantic_type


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
