"""Native exports of bundled standard modules, independent of LLVM."""

from src.analyzer.symbols import FunctionSymbol, HandleSymbol, qualified_codegen_name
from src.analyzer.types import (
    BYTE,
    FLOAT64,
    INT32,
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
    TcpStreamType,
)

# The records that src/std/io.sl, src/std/net.sl and src/std/fs.sl declare. Natives return them, so their C layout is in
# src/runtime/std/results.h.
IO_ERROR = RecordType(qualified_codegen_name("std.io", "IoError"))
NET_ERROR = RecordType(qualified_codegen_name("std.net", "NetError"))
FILE_INFO = RecordType(qualified_codegen_name("std.fs", "FileInfo"))
# The error records that main can return, with the word that names them on stderr.
STD_ERRORS: dict[SemanticType, str] = {IO_ERROR: "io", NET_ERROR: "net"}
TCP_STREAM = TcpStreamType(qualified_codegen_name("std.net", "TcpStream"))
_BYTES = CollectionType("list", BYTE)


def _io_task(success: SemanticType) -> TaskType:
    return TaskType(ResultType(success, IO_ERROR))


def _net_task(success: SemanticType) -> TaskType:
    return TaskType(ResultType(success, NET_ERROR))


def _io_result(success: SemanticType) -> ResultType:
    return ResultType(success, IO_ERROR)


# Each entry maps a name to its parameters, its return type, and its lowering: an LLVM intrinsic, or a C symbol.
# Every std.math function takes and returns float64, so its entry only names the parameters.
_NATIVE_FUNCTIONS: dict[str, dict[str, tuple[dict[str, SemanticType], SemanticType, str]]] = {
    "std.io": {
        "sleep": ({"milliseconds": INT64}, _io_task(NONE), "sigil_io_sleep"),
        "read_line": ({}, _io_task(OptionType(STRING)), "sigil_io_read_line"),
        "decode_utf8": ({"data": _BYTES}, STRING, "sigil_string_decode_utf8"),
        "encode_utf8": ({"text": STRING}, _BYTES, "sigil_string_encode_utf8"),
    },
    "std.net": {
        "resolve": ({"host": STRING}, _net_task(CollectionType("list", STRING)), "sigil_net_resolve"),
        "connect": ({"host": STRING, "port": INT32}, _net_task(TCP_STREAM), "sigil_net_connect"),
        "read": ({"stream": TCP_STREAM, "count": INT32}, _net_task(OptionType(_BYTES)), "sigil_net_read"),
        "write": ({"stream": TCP_STREAM, "data": _BYTES}, _net_task(NONE), "sigil_net_write"),
        "close": ({"stream": TCP_STREAM}, _net_task(NONE), "sigil_net_close"),
    },
    "std.fs": {
        "read_text": ({"path": STRING}, _io_result(STRING), "sigil_fs_read_text"),
        "read_bytes": ({"path": STRING}, _io_result(_BYTES), "sigil_fs_read_bytes"),
        "read_lines": ({"path": STRING}, _io_result(CollectionType("list", STRING)), "sigil_fs_read_lines"),
        "write_text": ({"path": STRING, "text": STRING}, _io_result(NONE), "sigil_fs_write_text"),
        "write_bytes": ({"path": STRING, "data": _BYTES}, _io_result(NONE), "sigil_fs_write_bytes"),
        "append_text": ({"path": STRING, "text": STRING}, _io_result(NONE), "sigil_fs_append_text"),
        "list_dir": ({"path": STRING}, _io_result(CollectionType("list", STRING)), "sigil_fs_list_dir"),
        "rename": ({"source": STRING, "target": STRING}, _io_result(NONE), "sigil_fs_rename"),
        "remove": ({"path": STRING}, _io_result(NONE), "sigil_fs_remove"),
        "stat_path": ({"path": STRING}, _io_result(FILE_INFO), "sigil_fs_stat_path"),
        "stat_link": ({"path": STRING}, _io_result(FILE_INFO), "sigil_fs_stat_link"),
        "make_one_dir": ({"path": STRING}, _io_result(NONE), "sigil_fs_make_one_dir"),
        "make_all_dirs": ({"path": STRING}, _io_result(NONE), "sigil_fs_make_all_dirs"),
        "remove_empty_dir": ({"path": STRING}, _io_result(NONE), "sigil_fs_remove_empty_dir"),
        "remove_tree": ({"path": STRING}, _io_result(NONE), "sigil_fs_remove_tree"),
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
# Modules whose natives block the calling thread, so async code cannot reach them.
_BLOCKING_MODULES = frozenset({"std.fs"})
# Natives that the Sigil file of the module wraps to add default values, which natives cannot have.
_PRIVATE_NATIVES = {
    "std.fs": frozenset({"stat_path", "stat_link", "make_one_dir", "make_all_dirs", "remove_empty_dir", "remove_tree"}),
}


def standard_functions(module_name: str) -> tuple[FunctionSymbol, ...]:
    symbols = []
    effects = frozenset({"Blocking"} if module_name in _BLOCKING_MODULES else ())
    for name, (parameters, returns, lowering) in _NATIVE_FUNCTIONS.get(module_name, {}).items():
        signature = FunctionType(name, tuple(parameters.values()), returns, tuple(parameters), effects=effects)
        symbols.append(
            FunctionSymbol(
                name,
                signature,
                signature=signature,
                codegen_name=qualified_codegen_name(module_name, name),
                native_intrinsic=lowering,
                is_private_native=name in _PRIVATE_NATIVES.get(module_name, ()),
            )
        )
    return tuple(symbols)


def standard_types(module_name: str) -> tuple[HandleSymbol, ...]:
    if module_name != "std.net":
        return ()
    return (HandleSymbol(TCP_STREAM.kind, TCP_STREAM, codegen_name=TCP_STREAM.name),)
