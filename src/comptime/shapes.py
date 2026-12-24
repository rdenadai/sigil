"""The types whose values the compiler can embed, described as JSON for the process that reads such a value."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    STRING,
    TO_BASE,
    ArrayType,
    CollectionType,
    EnumType,
    GenericType,
    MapType,
    OptionType,
    RecordType,
    SemanticType,
    TupleType,
    substitute_type,
)

_SCALARS = {
    "bool": BOOL,
    "byte": BYTE,
    "int8": INT8,
    "char": CHAR,
    "int32": INT32,
    "int64": INT64,
    "float32": FLOAT32,
    "float64": FLOAT64,
    "string": STRING,
}

# A type as JSON: the name of a scalar, or a list that starts with what the type is.
#     ["array", element, length]  ["list", element]  ["set", element]  ["values", element]  ["map", key, value]
#     ["tuple", element, ...]  ["option", value]  ["record", name, argument, ...]  ["enum", name, argument, ...]
# "values" is a tuple of any length. A record and an enum have the name of the generated code, since an enum can hold
# itself. `Description.fields` has their fields.
Shape = str | list


def key_of(shape: Shape) -> str:
    return json.dumps(shape)


@dataclass(slots=True)
class Description:
    """A type, and what a reader of its values needs to know about the types in it."""

    shape: Shape = ""
    # The name and the shape of each field of a record. An enum has such a list for each variant, after its name.
    fields: dict[str, list] = field(default_factory=dict)
    # The types that the generated code lays out as a struct. The fields of a variant have the name of the enum and
    # the number of the variant.
    structs: dict[str, SemanticType] = field(default_factory=dict)


def variant_key(shape: Shape, tag: int) -> str:
    return f"{key_of(shape)}.{tag}"


def describe(kind: SemanticType, records: Mapping[str, Any]) -> Description | None:
    """Describe a type, or return None when the compiler cannot embed its values.

    `records` has the symbol of each record by its name in the generated code.
    """
    found = Description()
    shape = _describe(substitute_type(kind, TO_BASE), records, found)
    if shape is None:
        return None
    found.shape = shape
    return found


def scalar_of(kind: object) -> str | None:
    """The shape of a scalar or a string, or None for another type."""
    return next((name for name, scalar in _SCALARS.items() if kind == scalar), None)


def _describe(kind: SemanticType, records: Mapping[str, Any], found: Description) -> Shape | None:
    def described(name: str, parts: tuple[SemanticType, ...]) -> list | None:
        shapes = [_describe(part, records, found) for part in parts]
        return None if None in shapes else [name, *shapes]

    shape: Shape | None = scalar_of(kind)
    if shape is not None:
        return shape
    if isinstance(kind, ArrayType):
        shape = described("array", (kind.element,))
        return shape and [*shape, kind.length]
    if isinstance(kind, MapType):
        return described("map", (kind.key, kind.value))
    if isinstance(kind, CollectionType):
        name = kind.name.partition("[")[0]
        return described(name, (kind.element,)) if name in {"list", "set"} else None
    if isinstance(kind, OptionType):
        shape = described("option", (kind.inner,))
    elif isinstance(kind, TupleType):
        shape = described("values" if kind.variadic else "tuple", kind.elements)
        if kind.variadic:
            return shape
    elif isinstance(kind, EnumType):
        return _describe_enum(kind, records, found)
    elif isinstance(kind, RecordType) or isinstance(kind, GenericType) and isinstance(kind.base, RecordType):
        return _describe_record(kind, records, found)
    if shape is not None:
        found.structs[key_of(shape)] = kind
    return shape


def _describe_record(kind: Any, records: Mapping[str, Any], found: Description) -> Shape | None:
    base, arguments = (kind.base, kind.arguments) if isinstance(kind, GenericType) else (kind, ())
    shape = _named("record", base.name, arguments, records, found)
    if shape is None or (symbol := records.get(base.name)) is None:
        return None
    if (key := key_of(shape)) not in found.fields:
        bindings = dict(zip(symbol.type_parameters, arguments, strict=True))
        kinds = {name: substitute_type(field.type, bindings) for name, field in symbol.fields.items()}
        fields = _describe_fields(kinds, records, found)
        if fields is None:
            return None
        found.fields[key] = fields
        found.structs[key] = kind
    return shape


def _describe_enum(kind: EnumType, records: Mapping[str, Any], found: Description) -> Shape | None:
    symbol = kind.symbol
    shape = _named("enum", symbol.codegen_name or symbol.name, kind.arguments, records, found)
    if shape is None or (key := key_of(shape)) in found.fields:
        return shape
    variants = found.fields[key] = []  # Known before its fields, which can hold the enum itself.
    possible = kind.variants()
    for tag, name in enumerate(symbol.variants):
        # A variant that this type cannot have keeps its tag, and no value needs its fields.
        fields = _describe_fields(kind.fields(name) if name in possible else {}, records, found)
        if fields is None:
            return None
        variants.append([name, fields])
        if fields:
            found.structs[variant_key(shape, tag)] = kind.variant(name)
    return shape


def _named(
    what: str, name: str, arguments: tuple[SemanticType, ...], records: Mapping[str, Any], found: Description
) -> list | None:
    shapes = [_describe(argument, records, found) for argument in arguments]
    return None if None in shapes else [what, name, *shapes]


def _describe_fields(kinds: Mapping[str, SemanticType], records: Mapping[str, Any], found: Description) -> list | None:
    described = []
    for name, kind in kinds.items():
        shape = _describe(substitute_type(kind, TO_BASE), records, found)
        if shape is None:
            return None
        described.append([name, shape])
    return described


def type_of(shape: Shape, symbol_of: Callable[[str], Any]) -> SemanticType:
    """The type that a shape describes. `symbol_of` finds a record or an enum by its name in the generated code."""
    if isinstance(shape, str):
        return _SCALARS[shape]
    what = shape[0]
    if what in {"record", "enum"}:
        arguments = tuple(type_of(part, symbol_of) for part in shape[2:])
        symbol = symbol_of(shape[1])
        if what == "enum":
            return symbol.applied(arguments)
        return GenericType(symbol.type, arguments) if arguments else symbol.type
    if what == "array":
        return ArrayType(type_of(shape[1], symbol_of), shape[2])
    parts = tuple(type_of(part, symbol_of) for part in shape[1:])
    if what == "map":
        return MapType(*parts)
    if what == "option":
        return OptionType(*parts)
    if what in {"tuple", "values"}:
        return TupleType(parts, variadic=what == "values")
    return CollectionType(what, *parts)


__all__ = ["Description", "Shape", "describe", "key_of", "scalar_of", "type_of", "variant_key"]
