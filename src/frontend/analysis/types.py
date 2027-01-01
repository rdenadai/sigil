"""Decode native semantic type descriptors for LLVM."""

from src.analyzer.core_protocols import ERROR
from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    CSTRING,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    ArrayType,
    ClassType,
    CollectionType,
    EnumType,
    FunctionType,
    GenericType,
    IteratorType,
    JunctionType,
    MapType,
    MatrixType,
    OptionType,
    PointerType,
    ProtocolType,
    RangeType,
    RecordType,
    ResultType,
    SemanticType,
    TaskType,
    TupleType,
    TypeParameterType,
    UnionType,
)
from src.frontend.analysis.packet import NativeUnsupported

PRIMITIVES: dict[str, SemanticType] = {
    str(kind): kind for kind in (BOOL, BYTE, CHAR, COMPLEX, CSTRING, FLOAT32, FLOAT64, INT8, INT32, INT64, NONE, STRING)
}
PRIMITIVES["tuple[]"] = TupleType(())
PRIMITIVES[ERROR.name] = ERROR


def type_arguments(inner):
    depth = 0
    start = 0
    for index, char in enumerate(inner):
        if char == "," and depth == 0:
            yield inner[start:index].strip()
            start = index + 1
        depth += (char == "[") - (char == "]")
    yield inner[start:].strip()


def wire_type(name, types):
    if name in types:
        return types[name]
    if name.startswith("$"):
        return TypeParameterType(name[1:])
    family, opening, inner = name.partition("[")
    if opening and inner.endswith("]"):
        written = tuple(type_arguments(inner[:-1])) if inner != "]" else ()
        if family == "array" and len(written) == 2:
            return ArrayType(wire_type(written[0], types), int(written[1]))
        arguments = tuple(wire_type(item, types) for item in written)
        if family in {"Callable", "Lambda"} or family.startswith("fn:"):
            if not arguments:
                raise ValueError(f"missing return type in {name!r}")
            display = {"Callable": "callable", "Lambda": "<lambda>"}.get(family, family[3:])
            return FunctionType(display, arguments[:-1], arguments[-1])
        if family == "Union" and arguments:
            return UnionType(arguments)
        if family in {"any", "all"} and arguments:
            return JunctionType(family, arguments)
        if family == "ptr" and len(arguments) == 1:
            return PointerType(arguments[0])
        if family == "Iterator" and len(arguments) == 1:
            return IteratorType(arguments[0])
        if family == "Task" and len(arguments) == 1:
            return TaskType(arguments[0])
        if family == "Matrix" and family not in types and len(arguments) == 1:
            return MatrixType(arguments[0])
        if family == "Option" and len(arguments) == 1:
            return OptionType(arguments[0])
        if family in {"list", "set"} and len(arguments) == 1:
            return CollectionType(family, arguments[0])
        if family == "range" and len(arguments) == 1:
            return RangeType(arguments[0])
        if family == "map" and len(arguments) == 2:
            return MapType(*arguments)
        if family == "tuple":
            return TupleType(arguments)
        if family == "tuple..." and len(arguments) == 1:
            return TupleType(arguments, variadic=True)
        if family == "Result" and len(arguments) == 2:
            return ResultType(*arguments)
        if isinstance(record := types.get(family), (RecordType, ClassType, ProtocolType)):
            return GenericType(record, arguments)
        if isinstance(enumeration := types.get(family), EnumType):
            return enumeration.symbol.applied(arguments)
    raise NativeUnsupported(f"native LLVM metadata for type {name!r} is unavailable")
