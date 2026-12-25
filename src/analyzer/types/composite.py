"""Types made of other types, and the types that a program declares."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.analyzer.types.base import CStringType, PrimitiveType, SemanticType


@dataclass(frozen=True, slots=True, eq=False)
class GenericType(SemanticType):
    """A user-defined generic type applied to concrete type arguments."""

    base: SemanticType
    arguments: tuple[SemanticType, ...]
    associated_bindings: tuple[tuple[str, SemanticType], ...]

    def __init__(
        self,
        base: SemanticType,
        arguments: tuple[SemanticType, ...],
        associated_bindings: tuple[tuple[str, SemanticType], ...] = (),
    ) -> None:
        argument_text = ", ".join(map(str, arguments))
        if associated_bindings:
            bindings_text = ", ".join(f"{name}={value}" for name, value in associated_bindings)
            argument_text = ", ".join(part for part in (argument_text, bindings_text) if part)
        object.__setattr__(self, "name", f"{base}[{argument_text}]")
        object.__setattr__(self, "base", base)
        object.__setattr__(self, "arguments", arguments)
        object.__setattr__(self, "associated_bindings", associated_bindings)


@dataclass(frozen=True, slots=True, eq=False)
class JunctionType(SemanticType):
    """Ordered multi-value type with existential or universal collapse."""

    mode: str
    members: tuple[SemanticType, ...]

    def __init__(self, mode: str, members: tuple[SemanticType, ...]) -> None:
        mode = mode.lower()
        if mode not in {"any", "all"} or not members:
            raise ValueError("junction types require mode 'any' or 'all' and at least one member type")
        object.__setattr__(self, "name", f"{mode}[{', '.join(map(str, members))}]")
        object.__setattr__(self, "mode", mode)
        object.__setattr__(self, "members", members)


@dataclass(frozen=True, slots=True, eq=False)
class OptionType(SemanticType):
    inner: SemanticType

    def __init__(self, inner: SemanticType) -> None:
        object.__setattr__(self, "name", JSON_NAME if inner.name == _JSON_VALUE else f"Option[{inner}]")
        object.__setattr__(self, "inner", inner)


@dataclass(frozen=True, slots=True, eq=False)
class ResultType(SemanticType):
    success: SemanticType
    error: SemanticType

    def __init__(self, success: SemanticType, error: SemanticType) -> None:
        object.__setattr__(self, "name", f"Result[{success}, {error}]")
        object.__setattr__(self, "success", success)
        object.__setattr__(self, "error", error)


@dataclass(frozen=True, slots=True, eq=False)
class IteratorType(SemanticType):
    element: SemanticType

    def __init__(self, element: SemanticType) -> None:
        object.__setattr__(self, "name", f"Iterator[{element}]")
        object.__setattr__(self, "element", element)


@dataclass(frozen=True, slots=True, eq=False)
class UnionType(SemanticType):
    members: tuple[SemanticType, ...]

    def __init__(self, members: tuple[SemanticType, ...]) -> None:
        # A nested union adds its members, so equal member sets name one type.
        flat = (kind for member in members for kind in (member.members if isinstance(member, UnionType) else (member,)))
        unique = tuple(sorted(set(flat), key=str))
        object.__setattr__(self, "name", "Union[{}]".format(", ".join(map(str, unique))))
        object.__setattr__(self, "members", unique)


@dataclass(frozen=True, slots=True, eq=False)
class ClassType(SemanticType):
    # The type names of every base, direct or not.
    bases: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, eq=False)
class ClassValueType(SemanticType):
    """Opaque nominal class value accepted only at decorator boundaries."""

    instance: SemanticType

    def __init__(self, instance: SemanticType) -> None:
        object.__setattr__(self, "name", f"ClassValue[{instance}]")
        object.__setattr__(self, "instance", instance)


@dataclass(frozen=True, slots=True, eq=False)
class RecordType(SemanticType):
    """Named immutable record type."""


@dataclass(frozen=True, slots=True, eq=False)
class CRecordType(RecordType):
    """A `@repr(C)` record, laid out as a C struct.

    ``c_name`` is its source name, which C code uses; ``fields`` is its symbol's field table, filled
    while the record is analyzed.
    """

    c_name: str = ""
    fields: Any = None


@dataclass(frozen=True, slots=True, eq=False)
class ProtocolType(SemanticType):
    type_parameters: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, eq=False)
class FunctionType(SemanticType):
    parameters: tuple[SemanticType, ...] = ()
    returns: SemanticType = SemanticType("none")
    parameter_names: tuple[str, ...] = ()
    defaults: tuple[object | None, ...] = ()
    effects: frozenset[str] = frozenset()
    default_effects: tuple[frozenset[str], ...] = ()
    # Declared with `pure` or `& {}`. Without it, a function with no effects can still print or write module state.
    pure: bool = False

    def _effectful_defaults(self) -> tuple[tuple[int, frozenset[str]], ...]:
        return tuple((index, effects) for index, effects in enumerate(self.default_effects) if effects)

    def __str__(self) -> str:
        clause = self.effects or self.pure
        name = f"{self.name} & {{{', '.join(sorted(self.effects))}}}" if clause else self.name
        defaults = "; ".join(
            f"{index}:{','.join(sorted(effects))}" for index, effects in enumerate(self.default_effects) if effects
        )
        return f"{name} [defaults {defaults}]" if defaults else name

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, FunctionType)
            and (self.name == other.name or SemanticType.__eq__(self, other))
            and self.effects == other.effects
            and self.pure == other.pure
            and self._effectful_defaults() == other._effectful_defaults()
            and self.parameters == other.parameters
            and self.returns == other.returns
        )

    def __hash__(self) -> int:
        return hash((self.name, self.parameters, self.returns, self.effects, self._effectful_defaults()))


@dataclass(frozen=True, slots=True, eq=False)
class CollectionType(SemanticType):
    element: SemanticType

    def __init__(self, kind: str, element: SemanticType) -> None:
        object.__setattr__(self, "name", f"{kind}[{element}]")
        object.__setattr__(self, "element", element)


@dataclass(frozen=True, slots=True, eq=False)
class ArrayType(SemanticType):
    element: SemanticType
    length: int

    def __init__(self, element: SemanticType, length: int) -> None:
        object.__setattr__(self, "name", f"array[{element}, {length}]")
        object.__setattr__(self, "element", element)
        object.__setattr__(self, "length", length)


@dataclass(frozen=True, slots=True, eq=False)
class MapType(SemanticType):
    key: SemanticType
    value: SemanticType

    def __init__(self, key: SemanticType, value: SemanticType) -> None:
        object.__setattr__(self, "name", f"map[{key}, {value}]")
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "value", value)


@dataclass(frozen=True, slots=True, eq=False)
class TupleType(SemanticType):
    elements: tuple[SemanticType, ...]
    variadic: bool = False

    def __init__(self, elements: tuple[SemanticType, ...], variadic: bool = False) -> None:
        suffix = ", ..." if variadic else ""
        object.__setattr__(self, "name", "tuple[{}{}]".format(", ".join(map(str, elements)), suffix))
        object.__setattr__(self, "elements", elements)
        object.__setattr__(self, "variadic", variadic)


@dataclass(frozen=True, slots=True, eq=False)
class EntryType(TupleType):
    """Immutable key/value pair yielded by map iteration."""

    def __init__(self, key: SemanticType, value: SemanticType) -> None:
        object.__setattr__(self, "name", f"Entry[{key}, {value}]")
        object.__setattr__(self, "elements", (key, value))
        object.__setattr__(self, "variadic", False)


@dataclass(frozen=True, slots=True, eq=False)
class RangeType(SemanticType):
    element: SemanticType
    inclusive: bool = False

    def __init__(self, element: SemanticType, inclusive: bool = False) -> None:
        object.__setattr__(self, "name", f"range[{element}]")
        object.__setattr__(self, "element", element)
        object.__setattr__(self, "inclusive", inclusive)


@dataclass(frozen=True, slots=True, eq=False)
class PointerType(SemanticType):
    """Opaque C pointer ``ptr[T]``: a program passes, compares and null-checks it, but never reads through it."""

    target: SemanticType

    def __init__(self, target: SemanticType) -> None:
        object.__setattr__(self, "name", f"ptr[{target}]")
        object.__setattr__(self, "target", target)


@dataclass(frozen=True, slots=True, eq=False)
class CFunctionPointerType(PointerType):
    """``cfn[P..., R]``: a C function pointer, only a parameter type of an extern import.

    The argument is a Sigil function that C calls back through a generated C entry point.
    """

    def __init__(self, signature: FunctionType) -> None:
        names = ", ".join(map(str, (*signature.parameters, signature.returns)))
        object.__setattr__(self, "name", f"cfn[{names}]")
        object.__setattr__(self, "target", signature)

    @property
    def signature(self) -> FunctionType:
        assert isinstance(self.target, FunctionType)
        return self.target


# `Json` of std.formats.json: the only type that contains itself. It is an ordinary Option of a union, and its name ends
# every text. A walk through the parts of a type would come back to it, so the walk stops where `is_json` is true.
JSON_NAME = "sigil_module_3_std_7_formats_4_json___Json"
_JSON_VALUE = f"Union[bool, float64, int64, list[{JSON_NAME}], map[string, {JSON_NAME}], string]"


def _json_type() -> OptionType:
    json = OptionType(SemanticType(_JSON_VALUE))
    members = (*map(PrimitiveType, ("bool", "float64", "int64", "string")), CollectionType("list", json))
    object.__setattr__(json, "inner", UnionType((*members, MapType(PrimitiveType("string"), json))))
    return json


JSON = _json_type()


def is_json(semantic_type: object) -> bool:
    return isinstance(semantic_type, OptionType) and semantic_type.name == JSON_NAME


def is_c_pointer(semantic_type: object) -> bool:
    return isinstance(semantic_type, (CStringType, PointerType))
