"""Native exports of bundled standard modules, independent of LLVM."""

from src.analyzer.symbols import FunctionSymbol, qualified_codegen_name
from src.analyzer.types import (
    BYTE,
    FLOAT64,
    INT64,
    NONE,
    STRING,
    CollectionType,
    FunctionType,
    OptionType,
    RecordType,
    ResultType,
    SemanticType,
    TaskType,
)

# The record that src/std/io.sl declares. Natives return it, so its C layout is in src/runtime/std/io.c.
IO_ERROR = RecordType(qualified_codegen_name("std.io", "IoError"))
_BYTES = CollectionType("list", BYTE)


def _io_task(success: SemanticType) -> TaskType:
    return TaskType(ResultType(success, IO_ERROR))


# Each entry maps a name to its parameters, its return type, and its lowering: an LLVM intrinsic, or a C symbol.
# Every std.math function takes and returns float64, so its entry only names the parameters.
_NATIVE_FUNCTIONS: dict[str, dict[str, tuple[dict[str, SemanticType], SemanticType, str]]] = {
    "std.io": {
        "sleep": ({"milliseconds": INT64}, _io_task(NONE), "sigil_io_sleep"),
        "read_line": ({}, _io_task(OptionType(STRING)), "sigil_io_read_line"),
        "decode_utf8": ({"data": _BYTES}, STRING, "sigil_string_decode_utf8"),
        "encode_utf8": ({"text": STRING}, _BYTES, "sigil_string_encode_utf8"),
    },
    "std.math": {
        name: (dict.fromkeys(parameters, FLOAT64), FLOAT64, lowering)
        for name, (parameters, lowering) in {
            "sqrt": (("x",), "llvm.sqrt"),
            "cbrt": (("x",), "cbrt"),
            "hypot": (("x", "y"), "hypot"),
            "pow": (("x", "y"), "llvm.pow"),
            "floor": (("x",), "llvm.floor"),
            "ceil": (("x",), "llvm.ceil"),
            "trunc": (("x",), "llvm.trunc"),
            "round": (("x",), "llvm.rint"),
            "exp": (("x",), "llvm.exp"),
            "log": (("x",), "llvm.log"),
            "log2": (("x",), "llvm.log2"),
            "log10": (("x",), "llvm.log10"),
            "sin": (("x",), "llvm.sin"),
            "cos": (("x",), "llvm.cos"),
            "tan": (("x",), "tan"),
            "asin": (("x",), "asin"),
            "acos": (("x",), "acos"),
            "atan": (("x",), "atan"),
            "atan2": (("y", "x"), "atan2"),
        }.items()
    },
}


def standard_functions(module_name: str) -> tuple[FunctionSymbol, ...]:
    symbols = []
    for name, (parameters, returns, lowering) in _NATIVE_FUNCTIONS.get(module_name, {}).items():
        signature = FunctionType(name, tuple(parameters.values()), returns, tuple(parameters))
        symbols.append(
            FunctionSymbol(
                name,
                signature,
                signature=signature,
                codegen_name=qualified_codegen_name(module_name, name),
                native_intrinsic=lowering,
            )
        )
    return tuple(symbols)
