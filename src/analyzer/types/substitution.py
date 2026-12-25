"""Put types in the place of type parameters. An enum type does it for the fields of its variants."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar, overload

from src.analyzer.types.base import AssociatedType, PartType, SemanticType, TypeParameterType
from src.analyzer.types.composite import (
    ArrayType,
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
    TupleType,
    UnionType,
    JSON_NAME,
)
from src.analyzer.types.handles import HandleType, MatrixType, TaskType, WorkerHandleType


@dataclass(frozen=True, slots=True, eq=False)
class EnumType(HandleType):
    """A value of an enum: a counted cell that holds the variant and its fields, which never change."""

    kind: ClassVar[str] = "enum"
    runtime: ClassVar[str] = "sigil_enum"
    # The `EnumSymbol`, which lets every stage reach the variants without a lookup by name.
    symbol: Any = field(repr=False)
    arguments: tuple[SemanticType, ...]

    def __init__(self, name: str, symbol: Any, arguments: tuple[SemanticType, ...] = ()) -> None:
        object.__setattr__(self, "name", f"{name}[{', '.join(map(str, arguments))}]" if arguments else name)
        object.__setattr__(self, "symbol", symbol)
        object.__setattr__(self, "arguments", arguments)

    def variant(self, name: str) -> SemanticType:
        """The hidden record type that holds the fields of a variant."""
        record = self.symbol.variants[name]
        return GenericType(record.type, record.arguments_in(self.arguments)) if self.arguments else record.type

    def variants(self) -> list[str]:
        """The names of the variants that a value of this type can be."""
        records = self.symbol.variants
        if not self.arguments:  # The name of a generic enum alone stands for all of its types.
            return list(records)
        return [name for name, record in records.items() if record.solve(self.arguments) is not None]

    def fields(self, name: str) -> dict[str, SemanticType]:
        """The types of the fields of a variant, for a search through a type.

        A part of an unknown type has the name of the type parameter of the variant. So a search through a type that
        contains itself comes back to a type that it has seen.
        """
        record = self.symbol.variants[name]
        bindings = dict(zip(record.type_parameters, record.arguments_in(self.arguments), strict=True))
        solution = record.solve(self.arguments)
        parts: dict[str, SemanticType] = {}
        if solution is not None:
            parts = {part: TypeParameterType(own) for part, own in solution.parts.items()}
        return {
            field_name: substitute_type(substitute_type(field.type, bindings), parts)
            for field_name, field in record.fields.items()
        }


# The substitutions that put the base type in the place of each refinement type.
TO_BASE: dict[str, SemanticType] = {}


@overload
def substitute_type(semantic_type: FunctionType, substitutions: dict[str, SemanticType]) -> FunctionType: ...


@overload
def substitute_type(semantic_type: SemanticType, substitutions: dict[str, SemanticType]) -> SemanticType: ...


def substitute_type(semantic_type: SemanticType, substitutions: dict[str, SemanticType]) -> SemanticType:
    if substitutions is TO_BASE and semantic_type.wide is not None:
        semantic_type = semantic_type.wide
    if isinstance(semantic_type, PartType) and semantic_type.name not in substitutions:
        whole = substitute_type(semantic_type.whole, substitutions)
        return semantic_type if whole == semantic_type.whole else semantic_type.of(whole)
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
        if semantic_type.name == JSON_NAME:
            return semantic_type
        return OptionType(substitute_type(semantic_type.inner, substitutions))
    if isinstance(semantic_type, ResultType):
        return ResultType(
            substitute_type(semantic_type.success, substitutions),
            substitute_type(semantic_type.error, substitutions),
        )
    if isinstance(semantic_type, IteratorType):
        return IteratorType(substitute_type(semantic_type.element, substitutions))
    if isinstance(semantic_type, TaskType):
        return TaskType(substitute_type(semantic_type.result, substitutions))
    if isinstance(semantic_type, WorkerHandleType):
        return type(semantic_type)(substitute_type(semantic_type.element, substitutions))
    if isinstance(semantic_type, MatrixType):
        return MatrixType(substitute_type(semantic_type.element, substitutions))
    if isinstance(semantic_type, EntryType):
        return EntryType(
            substitute_type(semantic_type.elements[0], substitutions),
            substitute_type(semantic_type.elements[1], substitutions),
        )
    # A refinement has no type parameters, and only its own object is the type.
    if isinstance(semantic_type, TupleType) and semantic_type.wide is None:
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
            semantic_type.pure,
        )
    if isinstance(semantic_type, EnumType) and semantic_type.arguments:
        return semantic_type.symbol.applied(
            tuple(substitute_type(argument, substitutions) for argument in semantic_type.arguments)
        )
    if isinstance(semantic_type, GenericType) and semantic_type.wide is None:
        return GenericType(
            semantic_type.base,
            tuple(substitute_type(argument, substitutions) for argument in semantic_type.arguments),
            tuple((name, substitute_type(value, substitutions)) for name, value in semantic_type.associated_bindings),
        )
    return semantic_type
