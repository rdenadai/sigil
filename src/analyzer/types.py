"""Canonical semantic types and compatibility rules."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, ClassVar, overload

# A check writes `array[int32, ?]` for an array whose length only a build knows. It is equal to one of any length, so
# a check reports no difference that the build may not find.
_UNKNOWN_LENGTH = ", ?]"
_LENGTH = re.compile(r", (?:\?|\d+)(?=\])")


@dataclass(frozen=True, slots=True, eq=False)
class SemanticType:
    """Base class for analyzer types."""

    # The type without its refinements, for `type Port = int32 where ...`; see src/analyzer/refinements.
    wide: ClassVar[SemanticType | None] = None
    # The refinement that this one narrows further, for `type Small = Port where ...`.
    parent: ClassVar[SemanticType | None] = None

    name: str

    def __str__(self) -> str:
        return self.name

    def __eq__(self, other: object) -> bool:
        if isinstance(other, SemanticType):
            return (
                self.name == other.name
                or (_UNKNOWN_LENGTH in self.name or _UNKNOWN_LENGTH in other.name)
                and _LENGTH.sub("", self.name) == _LENGTH.sub("", other.name)
            )
        if isinstance(other, str):
            return self.name.lower() == other.lower()
        return getattr(other, "name", "").lower() == self.name.lower()

    def __hash__(self) -> int:
        return hash(self.name)


@dataclass(frozen=True, slots=True, eq=False)
class UnknownType(SemanticType):
    reason: str = ""

    def __init__(self, reason: str = "") -> None:
        object.__setattr__(self, "name", "Unknown")
        object.__setattr__(self, "reason", reason)


@dataclass(frozen=True, slots=True, eq=False)
class PrimitiveType(SemanticType):
    pass


@dataclass(frozen=True, slots=True, eq=False)
class TypeParameterType(SemanticType):
    """A type parameter declared by a generic function or class."""


@dataclass(frozen=True, slots=True, eq=False)
class AssociatedType(SemanticType):
    """An associated type requirement declared by a protocol."""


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
        object.__setattr__(self, "name", f"Option[{inner}]")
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
class HandleType(SemanticType):
    """Compiler-owned value that the runtime counts. Only an enum and a matrix have ==, a print form and a hash."""

    # The name that messages use, and the prefix of the C functions `<prefix>_retain` and `<prefix>_release`.
    kind: ClassVar[str]
    runtime: ClassVar[str]


@dataclass(frozen=True, slots=True, eq=False)
class TaskType(HandleType):
    """Compiler-owned handle for a cold or running async computation."""

    kind: ClassVar[str] = "Task"
    runtime: ClassVar[str] = "sigil_task"
    result: SemanticType

    def __init__(self, result: SemanticType) -> None:
        object.__setattr__(self, "name", f"Task[{result}]")
        object.__setattr__(self, "result", result)


@dataclass(frozen=True, slots=True, eq=False)
class MatrixType(HandleType):
    """A numeric matrix. Its shape belongs to the value, not to the type."""

    kind: ClassVar[str] = "Matrix"
    runtime: ClassVar[str] = "sigil_matrix"
    element: SemanticType

    def __init__(self, element: SemanticType) -> None:
        object.__setattr__(self, "name", f"Matrix[{element}]")
        object.__setattr__(self, "element", element)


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
        record = self.symbol.variants[name].type
        return GenericType(record, self.arguments) if self.arguments else record

    def fields(self, name: str) -> dict[str, SemanticType]:
        """The fields of a variant, with the type arguments of this type."""
        bindings = dict(zip(self.symbol.type_parameters, self.arguments, strict=True))
        declared = self.symbol.variants[name].fields
        return {field_name: substitute_type(field.type, bindings) for field_name, field in declared.items()}


@dataclass(frozen=True, slots=True, eq=False)
class TcpStreamType(HandleType):
    """The TCP connection that std.net opens."""

    kind: ClassVar[str] = "TcpStream"
    runtime: ClassVar[str] = "sigil_stream"


@dataclass(frozen=True, slots=True, eq=False)
class ChildType(HandleType):
    """A child process that std.process started."""

    kind: ClassVar[str] = "Child"
    runtime: ClassVar[str] = "sigil_process_child"


@dataclass(frozen=True, slots=True, eq=False)
class PipeType(HandleType):
    """A pipe to the stdin, stdout or stderr of a child process. It shares the stream code of TcpStream."""

    kind: ClassVar[str] = "Pipe"
    runtime: ClassVar[str] = "sigil_stream"


@dataclass(frozen=True, slots=True, eq=False)
class SharedBufferType(HandleType):
    """Bytes that several processes map, from std.shared."""

    kind: ClassVar[str] = "SharedBuffer"
    runtime: ClassVar[str] = "sigil_shared_buffer"


@dataclass(frozen=True, slots=True, eq=False)
class FileHandleType(HandleType):
    """The open file or memory buffer behind the classes File and Buffer of std.io."""

    kind: ClassVar[str] = "FileHandle"
    runtime: ClassVar[str] = "sigil_file"


# What qualified_codegen_name puts before the names of std.worker.
_WORKER_PREFIX = "sigil_module_3_std_6_worker___"


@dataclass(frozen=True, slots=True, eq=False)
class WorkerHandleType(HandleType):
    """A handle of std.worker. It names the type of the values that cross between the workers."""

    element: SemanticType

    def __init__(self, element: SemanticType) -> None:
        object.__setattr__(self, "name", f"{_WORKER_PREFIX}{self.kind}[{element}]")
        object.__setattr__(self, "element", element)


@dataclass(frozen=True, slots=True, eq=False, init=False)
class WorkerType(WorkerHandleType):
    """A started worker. The element is what its entry returns."""

    kind: ClassVar[str] = "Worker"
    runtime: ClassVar[str] = "sigil_worker"


@dataclass(frozen=True, slots=True, eq=False, init=False)
class SenderType(WorkerHandleType):
    """The sending end of a channel."""

    kind: ClassVar[str] = "Sender"
    runtime: ClassVar[str] = "sigil_sender"


@dataclass(frozen=True, slots=True, eq=False, init=False)
class ReceiverType(WorkerHandleType):
    """The receiving end of a channel. One worker has it at a time."""

    kind: ClassVar[str] = "Receiver"
    runtime: ClassVar[str] = "sigil_receiver"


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
class CStringType(PrimitiveType):
    """A borrowed, NUL-terminated C string that C code owns; it may be null.

    Checks use ``isinstance``: types compare by name, and a user type may be named ``cstring``.
    """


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


def is_c_pointer(semantic_type: object) -> bool:
    return isinstance(semantic_type, (CStringType, PointerType))


# The substitutions that put the base type in the place of each refinement type.
TO_BASE: dict[str, SemanticType] = {}


@overload
def substitute_type(semantic_type: FunctionType, substitutions: dict[str, SemanticType]) -> FunctionType: ...


@overload
def substitute_type(semantic_type: SemanticType, substitutions: dict[str, SemanticType]) -> SemanticType: ...


def substitute_type(semantic_type: SemanticType, substitutions: dict[str, SemanticType]) -> SemanticType:
    if substitutions is TO_BASE and semantic_type.wide is not None:
        semantic_type = semantic_type.wide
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


UNKNOWN = UnknownType()
BOOL = PrimitiveType("bool")
BYTE = PrimitiveType("byte")
INT8 = PrimitiveType("int8")
INT32 = PrimitiveType("int32")
INT64 = PrimitiveType("int64")
FLOAT32 = PrimitiveType("float32")
FLOAT64 = PrimitiveType("float64")
COMPLEX = PrimitiveType("complex")
STRING = PrimitiveType("string")
CHAR = PrimitiveType("char")
NONE = PrimitiveType("none")
ELLIPSIS = PrimitiveType("ellipsis")
OBJECT = PrimitiveType("object")
CALLABLE = PrimitiveType("callable")
CSTRING = CStringType("cstring")

# In the order of `sigil_matrix_dtype` in src/runtime/matrix/matrix.h.
MATRIX_ELEMENTS = (BOOL, INT8, INT32, INT64, FLOAT32, FLOAT64)
_NUMERIC_ORDER = (BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX)
# The types with `<`, `min`, `max`, and `list.sort`, in the order of `sigil_comparisons` in src/runtime/lists.c.
ORDERED_TYPES = (BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, CHAR, STRING)
_NUMERIC_INDEX = {kind: index for index, kind in enumerate(_NUMERIC_ORDER)}
_PRINT_SUFFIXES: dict[SemanticType, str] = {
    BYTE: "i32",
    INT8: "i32",
    CHAR: "char",
    INT32: "i32",
    INT64: "i64",
    FLOAT32: "f32",
    FLOAT64: "f64",
    COMPLEX: "complex",
    BOOL: "bool",
    STRING: "string",
}


def builtin_print_suffix(semantic_type: SemanticType) -> str | None:
    """Select the runtime printer of a value that is not a collection. Junctions have separate printers."""
    return _PRINT_SUFFIXES.get(semantic_type)


def is_printable(semantic_type: SemanticType) -> bool:
    """Report whether ``print`` accepts a concrete type. A collection depends on its elements."""
    if isinstance(semantic_type, MapType):
        return is_printable(semantic_type.key) and is_printable(semantic_type.value)
    if isinstance(semantic_type, TupleType):
        return all(is_printable(element) for element in semantic_type.elements)
    if isinstance(semantic_type, ArrayType) or (
        isinstance(semantic_type, CollectionType) and semantic_type.name.startswith(("list[", "set["))
    ):
        return is_printable(semantic_type.element)
    if isinstance(semantic_type, MatrixType):
        return True
    return builtin_print_suffix(semantic_type) is not None


def promote_numeric(left: SemanticType, right: SemanticType) -> SemanticType:
    """Return the least-wide numeric type for two operands."""
    if left not in _NUMERIC_INDEX or right not in _NUMERIC_INDEX:
        return UNKNOWN
    return _NUMERIC_ORDER[max(_NUMERIC_INDEX[left], _NUMERIC_INDEX[right])]


def same_type_argument(target: SemanticType, value: SemanticType) -> bool:
    """Return whether two type arguments select the same generic class.

    Generic classes are invariant: each specialization has its own layout, and a
    shared object cannot be copied into another one without losing its identity.
    """
    return target == value or (can_assign(target, value) and can_assign(value, target))


def narrows(value: SemanticType, target: SemanticType) -> bool:
    """Tell whether a value of the refined type ``value`` passed the check of the refined type ``target``."""
    if isinstance(value, UnionType):
        return all(narrows(member, target) for member in value.members)
    while value != target:
        if value.parent is None:
            return False
        value = value.parent
    return True


def keeps_refinement(target: SemanticType, value: SemanticType) -> bool:
    """Whether a collection keeps its refined element: another name for it could otherwise store any base value."""
    from src.analyzer.type_parts import holds_refinement

    return target == value or not holds_refinement(value)


def takes_junction(parameter: SemanticType) -> bool:
    """Report whether a parameter receives a whole junction; any other parameter gets one member for each call."""
    while isinstance(parameter, OptionType):
        parameter = parameter.inner
        if parameter == BOOL:
            return False
    return parameter == BOOL or isinstance(parameter, JunctionType)


def can_assign(target: SemanticType, value: SemanticType) -> bool:
    """Return whether ``value`` can be assigned to ``target``."""
    if isinstance(target, UnknownType) or isinstance(value, UnknownType):
        return True
    if target.wide is not None:
        # Only a check gives a value this type.
        return narrows(value, target)
    if value.wide is not None and not isinstance(target, (OptionType, UnionType)):
        value = value.wide
    if isinstance(target, FunctionType) and isinstance(value, FunctionType):
        return (
            target.effects == value.effects
            and (value.pure or not target.pure)
            and len(target.parameters) == len(value.parameters)
            and all(
                _same_callable_type(expected, actual)
                for expected, actual in zip(target.parameters, value.parameters, strict=True)
            )
            and _same_callable_type(target.returns, value.returns)
        )
    if isinstance(target, CFunctionPointerType) and isinstance(value, FunctionType):
        # The analyzer checks that the argument is a function C can call; see _check_c_callback.
        return not value.effects and (value.parameters, value.returns) == (
            target.signature.parameters,
            target.signature.returns,
        )
    if isinstance(target, JunctionType) and isinstance(value, JunctionType):
        return target.mode == value.mode and all(
            any(can_assign(allowed_type, member_type) for allowed_type in target.members)
            for member_type in value.members
        )
    if target == BOOL and isinstance(value, JunctionType):
        return all(
            all(can_assign(BOOL, nested_member) for nested_member in member_type.members)
            if isinstance(member_type, JunctionType)
            else can_assign(BOOL, member_type)
            for member_type in value.members
        )
    if target == value:
        return True
    if value == NONE and isinstance(target, OptionType):
        return True
    if target == FLOAT32 and value in {BYTE, INT8, INT32}:
        return True
    if target == FLOAT64 and value in {BYTE, INT8, INT32, INT64, FLOAT32}:
        return True
    if target == COMPLEX and value in set(_NUMERIC_ORDER[:-1]):
        return True
    if target == INT32 and value in {BYTE, INT8}:
        return True
    if target == INT64 and value in {BYTE, INT8, INT32}:
        return True
    if target == OBJECT and isinstance(value, ClassType):
        return True
    if isinstance(target, PrimitiveType) and target == CALLABLE and isinstance(value, FunctionType):
        return True
    value_class = value.base if isinstance(value, GenericType) else value
    if isinstance(target, ClassType) and isinstance(value_class, ClassType):
        return target.name == value_class.name or target.name in value_class.bases
    if isinstance(target, GenericType) and isinstance(value, GenericType):
        return (
            target.base == value.base
            and len(target.arguments) == len(value.arguments)
            and all(
                same_type_argument(expected, actual)
                if isinstance(target.base, ClassType)
                else can_assign(expected, actual)
                for expected, actual in zip(target.arguments, value.arguments, strict=True)
            )
        )
    if isinstance(target, OptionType) and isinstance(value, OptionType):
        return can_assign(target.inner, value.inner)
    if isinstance(target, ResultType) and isinstance(value, ResultType):
        return can_assign(target.success, value.success) and can_assign(target.error, value.error)
    if isinstance(target, IteratorType) and isinstance(value, IteratorType):
        return can_assign(target.element, value.element)
    if isinstance(target, CollectionType) and isinstance(value, CollectionType):
        target_kind = target.name.split("[", 1)[0]
        value_kind = value.name.split("[", 1)[0]
        return (
            target_kind == value_kind
            and can_assign(target.element, value.element)
            and _keeps_purity(target.element, value.element)
            and keeps_refinement(target.element, value.element)
        )
    if isinstance(target, MapType) and isinstance(value, MapType):
        return (
            can_assign(target.key, value.key)
            and can_assign(target.value, value.value)
            and _keeps_purity(target.value, value.value)
            and keeps_refinement(target.key, value.key)
            and keeps_refinement(target.value, value.value)
        )
    if isinstance(target, TupleType) and isinstance(value, TupleType):
        if target.variadic:
            element = target.elements[0]
            if value.variadic:
                return can_assign(element, value.elements[0])
            return bool(value.elements) and all(can_assign(element, actual) for actual in value.elements)
        return (
            not value.variadic
            and len(target.elements) == len(value.elements)
            and all(
                can_assign(expected, actual) for expected, actual in zip(target.elements, value.elements, strict=True)
            )
        )
    if isinstance(target, RangeType) and isinstance(value, RangeType):
        return can_assign(target.element, value.element)
    if isinstance(target, OptionType):
        if isinstance(value, UnionType) and NONE in value.members:
            # Only a literal mixes None with values; its elements convert one by one.
            return all(can_assign(target, member) for member in value.members)
        return can_assign(target.inner, value)
    if isinstance(target, UnionType) and isinstance(value, UnionType):
        return all(can_assign(target, member) for member in value.members)
    if isinstance(target, UnionType):
        return any(can_assign(member, value) for member in target.members)
    if isinstance(value, UnionType):
        return all(can_assign(target, member) for member in value.members)
    return False


def _keeps_purity(target: SemanticType, value: SemanticType) -> bool:
    """Whether a collection keeps promising `& {}`: another name for it could otherwise store a function that prints."""
    if isinstance(target, OptionType) and isinstance(value, OptionType):
        return _keeps_purity(target.inner, value.inner)
    return not isinstance(value, FunctionType) or not isinstance(target, FunctionType) or target.pure == value.pure


def _same_callable_type(left: SemanticType, right: SemanticType) -> bool:
    if isinstance(left, FunctionType) and isinstance(right, FunctionType):
        return (
            left.effects == right.effects
            and left.pure == right.pure
            and len(left.parameters) == len(right.parameters)
            and all(
                _same_callable_type(expected, actual)
                for expected, actual in zip(left.parameters, right.parameters, strict=True)
            )
            and _same_callable_type(left.returns, right.returns)
        )
    return left == right


def can_cast(source: SemanticType, target: SemanticType) -> bool:
    """Return whether an explicit cast is supported.

    Covers the conversions the codegen lowers today: numeric<->numeric
    widening/narrowing, string<->numeric parsing/formatting,
    string<->bool parsing/formatting, char->int32/int64/byte code points,
    and any-value->bool comparison.
    """
    numeric = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}
    real_numeric = numeric - {COMPLEX}
    if source == target:
        return True
    if source in real_numeric and target in real_numeric:
        return True
    if source in real_numeric and target == COMPLEX:
        return True
    if source == STRING and target in real_numeric:
        return True
    if source in real_numeric and target == STRING:
        return True
    if source == STRING and target == BOOL:
        return True
    if source == BOOL and target == STRING:
        return True
    if source == CHAR and target == STRING:
        return True
    if source == STRING and target == CHAR:
        return True
    if isinstance(source, CStringType) and target == STRING:
        # Copies the C bytes; invalid UTF-8 becomes U+FFFD as in input().
        return True
    if source == CHAR and target in {BYTE, INT32, INT64}:
        # The code point; byte traps above 255. Lossy or unrelated targets need an explicit int32 first.
        return True
    if target == BOOL:
        return source in real_numeric or source == STRING or source == BOOL
    return False


def union_member_for_value(source: SemanticType, target: UnionType) -> SemanticType | None:
    """Return the member a value converts into: its own type, the first numeric widening, else the first fit."""
    if source in target.members:
        return source
    return next(
        (
            kind
            for kind in (INT32, INT64, FLOAT32, FLOAT64, COMPLEX)
            if kind in target.members and can_assign(kind, source)
        ),
        next((kind for kind in target.members if can_assign(kind, source)), None),
    )


__all__ = [
    "BOOL",
    "BYTE",
    "CALLABLE",
    "COMPLEX",
    "ClassType",
    "ClassValueType",
    "CollectionType",
    "CRecordType",
    "ELLIPSIS",
    "FLOAT32",
    "FLOAT64",
    "FunctionType",
    "GenericType",
    "JunctionType",
    "AssociatedType",
    "ArrayType",
    "INT8",
    "INT32",
    "INT64",
    "NONE",
    "OBJECT",
    "OptionType",
    "MapType",
    "PrimitiveType",
    "ProtocolType",
    "ResultType",
    "IteratorType",
    "ChildType",
    "FileHandleType",
    "EnumType",
    "HandleType",
    "MatrixType",
    "TaskType",
    "PipeType",
    "ReceiverType",
    "SenderType",
    "SharedBufferType",
    "TcpStreamType",
    "WorkerHandleType",
    "WorkerType",
    "RangeType",
    "STRING",
    "CHAR",
    "EntryType",
    "SemanticType",
    "UNKNOWN",
    "UnionType",
    "union_member_for_value",
    "TupleType",
    "TypeParameterType",
    "UnknownType",
    "can_assign",
    "can_cast",
    "promote_numeric",
    "substitute_type",
    "takes_junction",
]
