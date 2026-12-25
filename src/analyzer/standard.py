"""Native exports of bundled standard modules, independent of LLVM."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from src.analyzer.symbols import FunctionSymbol, HandleSymbol, module_codegen_prefix, qualified_codegen_name
from src.analyzer.type_parts import component_types
from src.analyzer.types import (
    ArchivePackerType,
    BOOL,
    BYTE,
    FLOAT32,
    FLOAT64,
    INT32,
    INT64,
    JSON,
    NONE,
    STRING,
    ChildType,
    ClassType,
    CollectionType,
    FileHandleType,
    FunctionType,
    DigestStateType,
    GzipStreamType,
    IteratorType,
    JunctionType,
    MapType,
    MatrixType,
    OptionType,
    PipeType,
    ReceiverType,
    RecordType,
    ResultType,
    SemanticType,
    SenderType,
    SharedBufferType,
    SqliteConnectionType,
    SqliteRequestType,
    TaskType,
    TcpListenerType,
    TcpStreamType,
    TupleType,
    TypeParameterType,
    UnionType,
    WeakCellType,
    WorkerType,
    UnknownType,
)
from src.parser.schema import ASTNode, ASTType

# The records that the std modules declare and natives return. Their C layout is in src/runtime/std/.
IO_ERROR = RecordType(qualified_codegen_name("std.files.io", "IoError"))
NET_ERROR = RecordType(qualified_codegen_name("std.network.net", "NetError"))
FILE_INFO = RecordType(qualified_codegen_name("std.files.fs", "FileInfo"))
PROCESS_ERROR = RecordType(qualified_codegen_name("std.system.process", "ProcessError"))
SHARED_ERROR = RecordType(qualified_codegen_name("std.system.shared", "SharedError"))
RANDOM_ERROR = RecordType(qualified_codegen_name("std.numbers.random", "RandomError"))
_DURATION = ClassType(qualified_codegen_name("std.chrono.time", "Duration"))
WORKER_ERROR = RecordType(qualified_codegen_name("std.concurrent.worker", "WorkerError"))
REGEX_ERROR = RecordType(qualified_codegen_name("std.formats.regex", "RegexError"))
MATRIX_ERROR = RecordType(qualified_codegen_name("std.numbers.matrix", "MatrixError"))
EXIT_STATUS = RecordType(qualified_codegen_name("std.system.process", "ExitStatus"))
# The error records that main can return, with the word that names them on stderr.
STD_ERRORS: dict[SemanticType, str] = {
    IO_ERROR: "io",
    NET_ERROR: "net",
    PROCESS_ERROR: "process",
    SHARED_ERROR: "shared",
    WORKER_ERROR: "worker",
    MATRIX_ERROR: "matrix",
    RANDOM_ERROR: "random",
}
TCP_STREAM = TcpStreamType(qualified_codegen_name("std.network.net", "TcpStream"))
FILE_HANDLE = FileHandleType(qualified_codegen_name("std.files.io", "FileHandle"))
ARCHIVE_PACKER = ArchivePackerType(qualified_codegen_name("std.files.archive.shared", "Packer"))
DIGEST_STATE = DigestStateType(qualified_codegen_name("std.files.digest", "State"))
WEAK_CELL = WeakCellType(qualified_codegen_name("std.language.weak", "Cell"))
GZIP_STREAM = GzipStreamType(qualified_codegen_name("std.files.gzip", "Stream"))
TCP_LISTENER = TcpListenerType(qualified_codegen_name("std.network.net", "TcpListener"))
CHILD = ChildType(qualified_codegen_name("std.system.process", "Child"))
PIPE = PipeType(qualified_codegen_name("std.system.process", "Pipe"))
SHARED_BUFFER = SharedBufferType(qualified_codegen_name("std.system.shared", "SharedBuffer"))
DATABASE_CONNECTION = SqliteConnectionType(qualified_codegen_name("std.data.sqlite", "Connection"))
DATABASE_REQUEST = SqliteRequestType(qualified_codegen_name("std.data.sqlite", "Request"))
# The functions of these modules compute in float64. A list[int64] would become a list[float64] and lose the last digits
# of large values, so they refuse it.
FLOAT_MODULES = tuple(
    module_codegen_prefix(module)
    for module in ("std.numbers.stats", "std.numbers.series", "std.numbers.linalg", "std.numbers.cluster")
)
# These functions return a Union, and each names the parameters that decide which member a call gets.
_DECIDED_BY = {
    qualified_codegen_name(module, name): parameters
    for module, name, *parameters in (
        ("std.numbers.series", "interpolate", "at"),
        ("std.numbers.series", "differences", "values"),
        ("std.numbers.series", "moving_average", "values"),
        ("std.numbers.series", "convolve", "values"),
        ("std.numbers.series", "correlate", "values"),
        ("std.numbers.linalg", "solve", "a", "b"),
        ("std.numbers.linalg", "least_squares", "a", "b"),
        ("std.numbers.linalg", "inverse", "a"),
    )
}
_BYTES = CollectionType("list", BYTE)
_APPEND_BYTES = (
    {"target": _BYTES, "source": _BYTES, "start": INT64, "end": INT64},
    NONE,
    "sigil_encoding_append_bytes",
)
# What SQLite stores. A program can also write a bool, which becomes 0 or 1.
DATABASE_VALUE = OptionType(UnionType((INT64, FLOAT64, STRING, _BYTES)))
DATABASE_ROW = MapType(STRING, DATABASE_VALUE)
_GIVEN_VALUE = OptionType(UnionType((BOOL, INT64, FLOAT64, STRING, _BYTES)))
DATABASE_GIVEN = UnionType((CollectionType("list", _GIVEN_VALUE), MapType(STRING, _GIVEN_VALUE)))


def _io_task(success: SemanticType) -> TaskType:
    return TaskType(ResultType(success, IO_ERROR))


def _net_task(success: SemanticType) -> TaskType:
    return TaskType(ResultType(success, NET_ERROR))


def _io_result(success: SemanticType) -> ResultType:
    return ResultType(success, IO_ERROR)


def _process_task(success: SemanticType) -> TaskType:
    return TaskType(ResultType(success, PROCESS_ERROR))


_FILE: dict[str, SemanticType] = {"source": FILE_HANDLE}
# What File and Buffer share. The natives of a File block, so each has an entry of its own.
_STREAM_FUNCTIONS: dict[str, tuple[dict[str, SemanticType], SemanticType, str]] = {
    "read": ({**_FILE, "count": INT32}, _io_result(OptionType(_BYTES)), "sigil_file_read"),
    "read_line": (_FILE, _io_result(OptionType(STRING)), "sigil_file_read_line"),
    "read_text": (_FILE, _io_result(STRING), "sigil_file_read_text"),
    "read_bytes": (_FILE, _io_result(_BYTES), "sigil_file_read_bytes"),
    "read_exact": ({**_FILE, "count": INT64}, _io_result(_BYTES), "sigil_file_read_exact"),
    "lines": (_FILE, IteratorType(STRING), "sigil_file_lines"),
    "write": ({**_FILE, "text": STRING}, _io_result(NONE), "sigil_file_write"),
    "write_line": ({**_FILE, "text": STRING}, _io_result(NONE), "sigil_file_write_line"),
    "write_bytes": ({**_FILE, "data": _BYTES}, _io_result(NONE), "sigil_file_write_bytes"),
}

# The type parameter of a native that works on every type. Its C function takes the type-ops descriptor of the type
# first, and pointers to the values.
_T = TypeParameterType("T")
_V = TypeParameterType("V")

_INDICES = CollectionType("list", INT64)
_PROGRAM = CollectionType("list", INT32)
_MATRIX_RESULT = ResultType(MatrixType(_T), MATRIX_ERROR)

_AT: dict[str, SemanticType] = {"buffer": SHARED_BUFFER, "offset": INT64}


def _shared_functions() -> dict[str, tuple[dict[str, SemanticType], SemanticType, str]]:
    """The natives of std.system.shared: each view and atomic exists once per number type."""
    created = ResultType(SHARED_BUFFER, SHARED_ERROR)
    functions: dict[str, tuple[dict[str, SemanticType], SemanticType]] = {
        "create": ({"name": STRING, "size": INT64}, created),
        "open": ({"name": STRING}, created),
        "unlink": ({"name": STRING}, ResultType(NONE, SHARED_ERROR)),
        "allocate": ({"size": INT64}, created),
        "size": ({"buffer": SHARED_BUFFER}, INT64),
        "read_bytes": ({**_AT, "count": INT64}, _BYTES),
        "write_bytes": ({**_AT, "data": _BYTES}, NONE),
    }
    for suffix, kind in (("u8", BYTE), ("i32", INT32), ("i64", INT64), ("f64", FLOAT64)):
        functions[f"get_{suffix}"] = (_AT, kind)
        functions[f"set_{suffix}"] = ({**_AT, "value": kind}, NONE)
    for suffix, kind in (("i32", INT32), ("i64", INT64)):
        functions[f"atomic_load_{suffix}"] = (_AT, kind)
        functions[f"atomic_store_{suffix}"] = ({**_AT, "value": kind}, NONE)
        functions[f"atomic_add_{suffix}"] = ({**_AT, "delta": kind}, kind)
        functions[f"compare_exchange_{suffix}"] = ({**_AT, "expected": kind, "desired": kind}, kind)
    return {name: (*signature, f"sigil_shared_{name}") for name, signature in functions.items()}


def _worker_functions() -> dict[str, tuple[dict[str, SemanticType], SemanticType, str]]:
    """The natives of std.concurrent.worker. src/analyzer/workers.py adds the parameters of the entry, and what can cross."""
    argument, returned = TypeParameterType("A"), TypeParameterType("R")
    functions: dict[str, tuple[dict[str, SemanticType], SemanticType]] = {
        "spawn": (
            {"entry": FunctionType("callable", (argument,), returned)},
            ResultType(WorkerType(returned), WORKER_ERROR),
        ),
        "join": ({"worker": WorkerType(returned)}, TaskType(ResultType(returned, WORKER_ERROR))),
        "cancel": ({"worker": WorkerType(returned)}, NONE),
        "channel": ({"capacity": INT32}, ResultType(TupleType((SenderType(_T), ReceiverType(_T))), WORKER_ERROR)),
        "send": ({"sender": SenderType(_T), "value": _T}, TaskType(ResultType(NONE, WORKER_ERROR))),
        "recv": ({"receiver": ReceiverType(_T)}, TaskType(ResultType(OptionType(_T), WORKER_ERROR))),
        "close": ({"sender": SenderType(_T)}, NONE),
        "cpu_count": ({}, INT32),
    }
    return {name: (*signature, f"sigil_worker_{name}") for name, signature in functions.items()}


def _sqlite_functions() -> dict[str, tuple[dict[str, SemanticType], SemanticType, str]]:
    """The natives of std.data.sqlite: a request takes the SQL and the values, and has the answer when it is done."""
    asked: dict[str, SemanticType] = {"request": DATABASE_REQUEST}
    named: dict[str, SemanticType] = {**asked, "name": STRING}
    place: dict[str, SemanticType] = {**asked, "row": INT64, "column": INT64}
    functions: dict[str, tuple[dict[str, SemanticType], SemanticType]] = {
        "connection_new": ({"path": STRING, "mode": INT32, "wait": INT64, "wal": BOOL}, DATABASE_CONNECTION),
        "request_new": ({"connection": DATABASE_CONNECTION, "kind": INT32, "sql": STRING}, DATABASE_REQUEST),
        "within": ({**asked, "owner": DATABASE_REQUEST}, NONE),
        "bind_null": (named, NONE),
        "bind_int": ({**named, "value": INT64}, NONE),
        "bind_real": ({**named, "value": FLOAT64}, NONE),
        "bind_text": ({**named, "value": STRING}, NONE),
        "bind_bytes": ({**named, "value": _BYTES}, NONE),
        "now": (asked, NONE),
        "pull": (asked, NONE),  # `now` for an iterator, which has no effect: the call that made it had one
        "later": (asked, TaskType(NONE)),
        "reason": (asked, INT32),
        "code": (asked, INT32),
        "message": (asked, STRING),
        "changes": (asked, INT64),
        "last_id": ({"connection": DATABASE_CONNECTION}, INT64),
        "finished": (asked, BOOL),
        "row_count": (asked, INT64),
        "column_count": (asked, INT64),
        "column_name": ({**asked, "column": INT64}, STRING),
        "kind_at": (place, INT32),
        "int_at": (place, INT64),
        "real_at": (place, FLOAT64),
        "text_at": (place, OptionType(STRING)),
        "bytes_at": (place, _BYTES),
    }
    return {name: (*signature, f"sigil_sqlite_{name}") for name, signature in functions.items()}


# Stops the program like an invalid list index does. Both modules of the collections with positions use it.
_INDEX_ERROR: dict[str, tuple[dict[str, SemanticType], SemanticType, str]] = {
    "index_error": ({"operation": STRING, "index": INT64, "length": INT64}, NONE, "sigil_index_error")
}
# Each entry maps a name to its parameters, its return type, and its lowering: an LLVM intrinsic, or a C symbol.
# Every std.numbers.math function takes and returns float64, so its entry only names the parameters.
_NATIVE_FUNCTIONS: dict[str, dict[str, tuple[dict[str, SemanticType], SemanticType, str]]] = {
    "std.files.io": {
        "read_line": ({}, _io_task(OptionType(STRING)), "sigil_io_read_line"),
        "read_bytes": ({"path": STRING}, _io_task(_BYTES), "sigil_io_read_bytes"),
        "read_text": ({"path": STRING}, _io_task(STRING), "sigil_io_read_text"),
        "write_bytes": ({"path": STRING, "data": _BYTES, "atomic": BOOL}, _io_task(NONE), "sigil_io_write_bytes"),
        "write_text": ({"path": STRING, "text": STRING, "atomic": BOOL}, _io_task(NONE), "sigil_io_write_text"),
        **{f"file_{name}": entry for name, entry in _STREAM_FUNCTIONS.items()},
        "file_flush": (_FILE, _io_result(NONE), "sigil_file_flush"),
        "file_sync": (_FILE, _io_result(NONE), "sigil_file_sync"),
        "file_position": (_FILE, _io_result(INT64), "sigil_file_position"),
        "file_seek": ({**_FILE, "position": INT64}, _io_result(NONE), "sigil_file_seek"),
        "file_size": (_FILE, _io_result(INT64), "sigil_file_size"),
        "file_truncate": ({**_FILE, "size": INT64}, _io_result(NONE), "sigil_file_truncate"),
        "file_close": (_FILE, _io_result(NONE), "sigil_file_close"),
        "file_is_terminal": (_FILE, BOOL, "sigil_file_is_terminal"),
        "standard_file": ({"descriptor": INT32}, FILE_HANDLE, "sigil_file_standard"),
        **{f"buffer_{name}": entry for name, entry in _STREAM_FUNCTIONS.items()},
        "buffer_new": ({"text": STRING}, FILE_HANDLE, "sigil_file_memory"),
        "buffer_text": (_FILE, _io_result(STRING), "sigil_file_memory_text"),
        "buffer_content": (_FILE, _BYTES, "sigil_file_memory_bytes"),
        "buffer_size": (_FILE, INT64, "sigil_file_memory_size"),
        "buffer_clear": (_FILE, NONE, "sigil_file_memory_clear"),
    },
    "std.network.net": {
        "resolve": ({"host": STRING}, _net_task(CollectionType("list", STRING)), "sigil_net_resolve"),
        "connect": (
            {"host": STRING, "port": INT32, "tls": BOOL, "trust": STRING},
            _net_task(TCP_STREAM),
            "sigil_tls_connect",
        ),
        "listen": (
            {"host": STRING, "port": INT32, "shared": BOOL, "certificate": STRING, "key": STRING},
            _net_task(TCP_LISTENER),
            "sigil_tls_listen",
        ),
        "accept": ({"listener": TCP_LISTENER}, _net_task(TCP_STREAM), "sigil_listener_accept"),
        "peer_host": ({"stream": TCP_STREAM}, STRING, "sigil_stream_peer_host"),
        "peer_port": ({"stream": TCP_STREAM}, INT32, "sigil_stream_peer_port"),
        "append_bytes": _APPEND_BYTES,
        "port": ({"listener": TCP_LISTENER}, INT32, "sigil_listener_port"),
        "stop": ({"listener": TCP_LISTENER}, NONE, "sigil_listener_stop"),
        "read": ({"stream": TCP_STREAM, "count": INT32}, _net_task(OptionType(_BYTES)), "sigil_stream_read"),
        "write": ({"stream": TCP_STREAM, "data": _BYTES}, _net_task(NONE), "sigil_stream_write"),
        "close": ({"stream": TCP_STREAM}, _net_task(NONE), "sigil_stream_close"),
    },
    "std.system.process": {
        "start_child": (
            {
                "program": STRING,
                "args": CollectionType("list", STRING),
                "cwd": STRING,
                "has_cwd": INT32,
                "names": CollectionType("list", STRING),
                "values": CollectionType("list", STRING),
                "inherit_env": INT32,
                "stdin": INT32,
                "stdout": INT32,
                "stderr": INT32,
                "kill_on_drop": INT32,
            },
            _process_task(CHILD),
            "sigil_process_start",
        ),
        "child_pipe": ({"child": CHILD, "index": INT32}, ResultType(PIPE, PROCESS_ERROR), "sigil_process_pipe"),
        "wait": ({"child": CHILD}, _process_task(EXIT_STATUS), "sigil_process_wait"),
        "kill": ({"child": CHILD, "signal": INT32}, ResultType(NONE, PROCESS_ERROR), "sigil_process_kill"),
        "pid": ({"child": CHILD}, INT32, "sigil_process_pid"),
        "read": ({"pipe": PIPE, "count": INT32}, _process_task(OptionType(_BYTES)), "sigil_stream_read"),
        "read_all": ({"pipe": PIPE}, _process_task(_BYTES), "sigil_stream_read_all"),
        "write": ({"pipe": PIPE, "data": _BYTES}, _process_task(NONE), "sigil_stream_write"),
        "close": ({"pipe": PIPE}, _process_task(NONE), "sigil_stream_close"),
        "id": ({}, INT32, "sigil_process_id"),
        "exit": ({"code": INT32}, NONE, "sigil_process_exit"),
        "wait_for_stop": ({}, TaskType(INT32), "sigil_process_wait_for_stop"),
        "finish_within": ({"limit": _DURATION}, NONE, "sigil_process_finish_within"),
    },
    "std.system.shared": _shared_functions(),
    "std.data.sqlite": _sqlite_functions(),
    "std.concurrent.worker": _worker_functions(),
    "std.files.archive.shared": {
        "open_file": ({"path": STRING, "how": INT32}, _io_result(FILE_HANDLE), "sigil_fs_open_file"),
        "layer": ({"file": FILE_HANDLE, "level": INT32}, NONE, "sigil_gzip_layer"),
        "open_part": (
            {
                "file": FILE_HANDLE,
                "name": STRING,
                "start": INT64,
                "stored": INT64,
                "form": INT32,
                "skip": INT64,
                "size": INT64,
                "crc": INT64,
                "lock": INT32,
                "password": STRING,
                "check": BYTE,
            },
            _io_result(FILE_HANDLE),
            "sigil_archive_open_part",
        ),
        "can_lock": ({}, BOOL, "sigil_archive_can_lock"),
        "packer_new": (
            {"level": INT32, "password": STRING, "salt": _BYTES},
            ARCHIVE_PACKER,
            "sigil_archive_packer_new",
        ),
        "packer_crc": ({"packer": ARCHIVE_PACKER}, INT64, "sigil_archive_packer_crc"),
        "pack": ({"packer": ARCHIVE_PACKER, "data": _BYTES, "last": BOOL}, _BYTES, "sigil_archive_pack"),
    },
    "std.files.digest": {
        "digest_of": ({"kind": INT32, "data": _BYTES}, _BYTES, "sigil_digest_of"),
        "signed": ({"key": _BYTES, "data": _BYTES}, _BYTES, "sigil_digest_hmac_sha256"),
        "equal_bytes": ({"first": _BYTES, "second": _BYTES}, BOOL, "sigil_digest_same"),
        "checksum": ({"data": _BYTES}, INT64, "sigil_digest_crc32"),
        "state_new": ({"kind": INT32}, DIGEST_STATE, "sigil_digest_state_new"),
        "state_add": ({"state": DIGEST_STATE, "data": _BYTES}, NONE, "sigil_digest_add"),
        "state_finish": ({"state": DIGEST_STATE}, _BYTES, "sigil_digest_finish"),
        "new_salt": ({}, _BYTES, "sigil_password_salt"),
        "scrypt": (
            {"password": _BYTES, "salt": _BYTES, "cost": INT32, "block": INT32, "lanes": INT32},
            _BYTES,
            "sigil_password_scrypt",
        ),
    },
    "std.files.gzip": {
        "open_file": ({"path": STRING, "how": INT32}, _io_result(FILE_HANDLE), "sigil_fs_open_file"),
        "stream_new": ({}, GZIP_STREAM, "sigil_gzip_stream_new"),
        "pack": ({"stream": GZIP_STREAM, "data": _BYTES, "last": BOOL, "level": INT32}, _BYTES, "sigil_gzip_pack"),
        "unpack": ({"stream": GZIP_STREAM, "data": _BYTES, "limit": INT64}, _BYTES, "sigil_gzip_unpack"),
        "problem": ({"stream": GZIP_STREAM, "ended": BOOL}, INT32, "sigil_gzip_problem"),
        "layer": ({"file": FILE_HANDLE, "level": INT32}, NONE, "sigil_gzip_layer"),
    },
    # The matrix kernels take the numbers of their types; see src/codegen/matrix/natives.py.
    "std.numbers.matrix": {
        "create": ({"operation": STRING, "shape": _INDICES, "fill": INT32}, MatrixType(_T), "sigil_matrix_create"),
        "fill": ({"operation": STRING, "shape": _INDICES, "value": _T}, MatrixType(_T), "sigil_matrix_fill"),
        "sequence": ({"start": _T, "stop": _T, "step": _T}, MatrixType(_T), "sigil_matrix_arange"),
        "spaced": ({"start": _T, "stop": _T, "count": INT64}, MatrixType(_T), "sigil_matrix_linspace"),
        "identity": ({"size": INT64}, MatrixType(_T), "sigil_matrix_eye"),
        "join": (
            {"operation": STRING, "matrices": CollectionType("list", MatrixType(_T)), "axis": INT64, "stacked": INT32},
            MatrixType(_T),
            "sigil_matrix_join",
        ),
        "nest": ({"operation": STRING, "values": _V}, _MATRIX_RESULT, "sigil_matrix_nest"),
        "flat": ({"operation": STRING, "values": _V, "shape": _INDICES}, _MATRIX_RESULT, "sigil_matrix_flat"),
        "combine": (
            {"operation": STRING, "kind": INT32, "left": MatrixType(_V), "right": MatrixType(_V)},
            _MATRIX_RESULT,
            "sigil_matrix_combine",
        ),
        "product": (
            {"operation": STRING, "left": MatrixType(_T), "right": MatrixType(_T)},
            _MATRIX_RESULT,
            "sigil_matrix_product",
        ),
        "pair": (
            {"operation": STRING, "kind": INT32, "left": MatrixType(_T), "right": MatrixType(_T)},
            MatrixType(_T),
            "sigil_matrix_pair",
        ),
        "compare": (
            {"operation": STRING, "kind": INT32, "left": MatrixType(_T), "right": MatrixType(_T)},
            MatrixType(BOOL),
            "sigil_matrix_pair",
        ),
        "choose": (
            {"mask": MatrixType(BOOL), "when_true": MatrixType(_T), "when_false": MatrixType(_T)},
            MatrixType(_T),
            "sigil_matrix_where",
        ),
        "close": (
            {"a": MatrixType(_T), "b": MatrixType(_T), "rtol": FLOAT64, "atol": FLOAT64},
            MatrixType(BOOL),
            "sigil_matrix_isclose",
        ),
        "test": ({"operation": STRING, "finite": BOOL, "m": MatrixType(_T)}, MatrixType(BOOL), "sigil_matrix_test"),
    },
    "std.data.collections.queues": _INDEX_ERROR,
    "std.data.collections": {
        **_INDEX_ERROR,
        "popcount": ({"bits": INT64}, INT64, "llvm.ctpop"),
        "hash_of": ({"value": _T}, INT64, "sigil_value_hash"),
        "secret_hash_of": ({"value": _T}, INT64, "sigil_value_secret_hash"),
        "values_equal": ({"left": _T, "right": _T}, BOOL, "sigil_values_equal"),
        # What `clone` gives. It ends the program for a type without a copy, whose collection has none either.
        "clone_of": ({"value": _T}, _T, "sigil_value_clone"),
        # Whether one reference holds an object, a list, or the object at an index of a list, and it is not frozen.
        "object_held_once": ({"value": _T}, BOOL, "sigil_object_held_once"),
        "list_held_once": ({"values": CollectionType("list", _T)}, BOOL, "sigil_list_held_once"),
        "item_held_once": (
            {"values": CollectionType("list", _T), "index": INT64},
            BOOL,
            "sigil_item_held_once",
        ),
    },
    "std.files.fs": {
        "read_text": ({"path": STRING}, _io_result(STRING), "sigil_fs_read_text"),
        "read_bytes": ({"path": STRING}, _io_result(_BYTES), "sigil_fs_read_bytes"),
        "read_lines": ({"path": STRING}, _io_result(CollectionType("list", STRING)), "sigil_fs_read_lines"),
        "overwrite_text": ({"path": STRING, "text": STRING}, _io_result(NONE), "sigil_fs_write_text"),
        "overwrite_bytes": ({"path": STRING, "data": _BYTES}, _io_result(NONE), "sigil_fs_write_bytes"),
        "replace_text": ({"path": STRING, "text": STRING}, _io_result(NONE), "sigil_fs_replace_text"),
        "replace_bytes": ({"path": STRING, "data": _BYTES}, _io_result(NONE), "sigil_fs_replace_bytes"),
        "append_text": ({"path": STRING, "text": STRING}, _io_result(NONE), "sigil_fs_append_text"),
        "list_dir": ({"path": STRING}, _io_result(CollectionType("list", STRING)), "sigil_fs_list_dir"),
        "rename": ({"source": STRING, "target": STRING}, _io_result(NONE), "sigil_fs_rename"),
        "copy": ({"source": STRING, "target": STRING}, _io_result(NONE), "sigil_fs_copy"),
        "remove": ({"path": STRING}, _io_result(NONE), "sigil_fs_remove"),
        "make_link": ({"target": STRING, "path": STRING}, _io_result(NONE), "sigil_fs_make_link"),
        "read_link": ({"path": STRING}, _io_result(STRING), "sigil_fs_read_link"),
        "set_mode": ({"path": STRING, "mode": INT32}, _io_result(NONE), "sigil_fs_set_mode"),
        "temp_dir": ({}, _io_result(STRING), "sigil_fs_temp_dir"),
        "current_dir": ({}, _io_result(STRING), "sigil_fs_current_dir"),
        "open_temporary": ({}, _io_result(FILE_HANDLE), "sigil_fs_open_temporary"),
        "open_file": ({"path": STRING, "how": INT32}, _io_result(FILE_HANDLE), "sigil_fs_open_file"),
        "stat_path": ({"path": STRING}, _io_result(FILE_INFO), "sigil_fs_stat_path"),
        "stat_link": ({"path": STRING}, _io_result(FILE_INFO), "sigil_fs_stat_link"),
        "make_one_dir": ({"path": STRING}, _io_result(NONE), "sigil_fs_make_one_dir"),
        "make_all_dirs": ({"path": STRING}, _io_result(NONE), "sigil_fs_make_all_dirs"),
        "remove_empty_dir": ({"path": STRING}, _io_result(NONE), "sigil_fs_remove_empty_dir"),
        "remove_tree": ({"path": STRING}, _io_result(NONE), "sigil_fs_remove_tree"),
    },
    # The answers to the operations of the effect std.language.testing.Draw. Only the handler that the compiler puts
    # around an explicit generator of a test calls them.
    "std.language.testing": {
        "draw_int32": ({"low": INT32, "high": INT32}, INT32, "sigil_draw_int32"),
        "draw_int64": ({"low": INT64, "high": INT64}, INT64, "sigil_draw_int64"),
        "draw_float64": ({"low": FLOAT64, "high": FLOAT64}, FLOAT64, "sigil_draw_float64"),
        "draw_bool": ({}, BOOL, "sigil_draw_bool"),
        "draw_size": ({}, INT32, "sigil_draw_size"),
        "draw_choice": ({"count": INT32}, INT32, "sigil_draw_choice"),
    },
    # std.files.fs imports std.files.path, so std.files.path has an entry of its own for what both need.
    "std.files.path": {"working_dir": ({}, _io_result(STRING), "sigil_fs_current_dir")},
    "std.chrono.time": {
        "clock_monotonic": ({}, INT64, "sigil_clock_monotonic"),
        "clock_system": ({}, INT64, "sigil_clock_system"),
        "sleep": ({"duration": _DURATION}, TaskType(NONE), "sigil_io_sleep_for"),
        "ended_within": ({"work": TaskType(_T), "limit": _DURATION}, BOOL, "sigil_io_ended_within"),
    },
    "std.concurrent.tasks": {"run_group": ({"work": TaskType(_T)}, NONE, "sigil_task_run_group")},
    "std.chrono.date.zones": {"zone_file": ({"path": STRING}, _BYTES, "sigil_clock_zone_file")},
    "std.numbers.random": {
        "system_seed": ({}, INT64, "sigil_entropy_seed"),
        "secure_bytes": ({"count": INT64}, ResultType(_BYTES, RANDOM_ERROR), "sigil_entropy_bytes"),
    },
    "std.language.weak": {
        "cell_of": ({"object": _T}, WEAK_CELL, "sigil_weak_cell_of"),
        "object_of": ({"cell": WEAK_CELL}, OptionType(_T), "sigil_weak_object"),
        "identity_of": ({"cell": WEAK_CELL}, INT64, "sigil_weak_identity"),
    },
    "std.formats.uuid": {"random_bits": ({}, INT64, "sigil_entropy_uuid")},
    # The Err of a native that reads a text is the position of what is wrong. encoding.sl writes the message.
    "std.formats.encoding": {
        "utf8": ({"text": STRING}, _BYTES, "sigil_string_encode_utf8"),
        "from_utf8_lossy": ({"data": _BYTES}, STRING, "sigil_string_decode_utf8"),
        "hex": ({"data": _BYTES}, STRING, "sigil_encoding_hex"),
        "hex_bytes": ({"text": STRING}, ResultType(_BYTES, INT64), "sigil_encoding_from_hex"),
        "base64_text": ({"data": _BYTES, "url": BOOL}, STRING, "sigil_encoding_base64"),
        "base64_bytes": ({"text": STRING, "url": BOOL}, ResultType(_BYTES, INT64), "sigil_encoding_from_base64"),
        "utf8_text": ({"data": _BYTES}, ResultType(STRING, INT64), "sigil_encoding_from_utf8"),
    },
    "std.network.http.wire": {
        "line_end": ({"data": _BYTES, "start": INT64}, INT64, "sigil_http_line_end"),
        "append_bytes": _APPEND_BYTES,
        "text_between": ({"data": _BYTES, "start": INT64, "end": INT64}, STRING, "sigil_string_decode_part"),
        "is_silent": ({"stream": TCP_STREAM}, BOOL, "sigil_stream_is_silent"),
        "is_secure": ({"stream": TCP_STREAM}, BOOL, "sigil_stream_is_secure"),
    },
    # As in std.files.io and std.files.fs, but async code can call them.
    "std.network.http.messages": {
        "file_details": ({"path": STRING}, _io_result(FILE_INFO), "sigil_fs_stat_path"),
        "open_file": ({"path": STRING, "how": INT32}, _io_result(FILE_HANDLE), "sigil_fs_open_file"),
        "size_of": (_FILE, _io_result(INT64), "sigil_file_size"),
        "read_part": ({**_FILE, "count": INT32}, _io_result(OptionType(_BYTES)), "sigil_file_read"),
    },
    "std.network.http.server": {
        "log_line": ({"line": STRING}, NONE, "sigil_http_log"),
        "is_open": ({"listener": TCP_LISTENER}, BOOL, "sigil_listener_is_open"),
    },
    "std.network.http.blocking": {
        "run": ({"work": TaskType(NONE)}, NONE, "sigil_http_run"),
        # Its server calls functions that can wait, one after the other. No other async code may do that.
        "call": (
            {"work": FunctionType("callable", (), NONE, effects=frozenset({"Blocking"}))},
            NONE,
            "sigil_http_call",
        ),
    },
    # The variant of an enum without fields in this place, or None after the last one.
    "std.formats.document": {"variant_at": ({"place": INT64}, OptionType(_T), "sigil_enum_variant_at")},
    # The text of the bytes from `start` up to `end`, without a copy of them in a list of its own.
    "std.formats.csv": {
        "text_between": ({"data": _BYTES, "start": INT64, "end": INT64}, STRING, "sigil_string_decode_part")
    },
    # Each takes the matrices as float64. `epsilon` is the distance between two numbers of the type that they had.
    "std.numbers.linalg": {
        "solved": (
            {"a": MatrixType(FLOAT64), "b": MatrixType(FLOAT64), "epsilon": FLOAT64},
            OptionType(MatrixType(FLOAT64)),
            "sigil_linalg_solve",
        ),
        "closest": (
            {"a": MatrixType(FLOAT64), "b": MatrixType(FLOAT64), "epsilon": FLOAT64},
            OptionType(MatrixType(FLOAT64)),
            "sigil_linalg_least_squares",
        ),
        "product_of": ({"a": MatrixType(FLOAT64)}, FLOAT64, "sigil_linalg_determinant"),
        "rows_of": ({"a": MatrixType(FLOAT64), "epsilon": FLOAT64}, INT64, "sigil_linalg_rank"),
        "length_of": ({"a": MatrixType(FLOAT64)}, FLOAT64, "sigil_linalg_norm"),
        "narrowed": ({"a": MatrixType(FLOAT64)}, MatrixType(FLOAT32), "sigil_linalg_narrow"),
    },
    # A compiled pattern is a list of numbers, and so are the places of its matches: see src/runtime/regex/.
    "std.formats.regex": {
        "parse_program": ({"pattern": STRING}, ResultType(_PROGRAM, REGEX_ERROR), "sigil_regex_parse"),
        "compile_program": ({"pattern": STRING}, _PROGRAM, "sigil_regex_compile"),
        "matches": ({"program": _PROGRAM, "text": STRING}, BOOL, "sigil_regex_match"),
        "places": ({"program": _PROGRAM, "text": STRING, "most": INT64}, _INDICES, "sigil_regex_places"),
        "part": ({"text": STRING, "start": INT64, "end": INT64}, STRING, "sigil_regex_part"),
        "replaced": ({"program": _PROGRAM, "text": STRING, "with": STRING}, STRING, "sigil_regex_replace"),
        "group_named": ({"program": _PROGRAM, "name": STRING}, INT64, "sigil_regex_group_named"),
        "group_numbered": ({"program": _PROGRAM, "number": INT64}, INT64, "sigil_regex_group_numbered"),
    },
    # `bits` has the number in its lowest `bytes`, 4 or 8. `part_of` stays inside the list.
    "std.formats.binary": {
        "float_bits": ({"value": FLOAT64, "bytes": INT64}, INT64, "sigil_encoding_float_bits"),
        "float_of": ({"bits": INT64, "bytes": INT64}, FLOAT64, "sigil_encoding_float_of"),
        "part_of": ({"data": _BYTES, "start": INT64, "count": INT64}, _BYTES, "sigil_encoding_part"),
        "append_bytes": _APPEND_BYTES,
    },
    "std.system.env": {
        "args": ({}, CollectionType("list", STRING), "sigil_env_args"),
        "get": ({"name": STRING}, OptionType(STRING), "sigil_env_get"),
        "vars": ({}, MapType(STRING, STRING), "sigil_env_vars"),
    },
    "std.system.log": {
        "start": ({"level": INT32, "format": INT32, "file": STRING}, NONE, "sigil_log_setup"),
        "lowest_level": ({}, INT32, "sigil_log_lowest"),
        "format_number": ({}, INT32, "sigil_log_form"),
        "now": ({}, STRING, "sigil_log_now"),
        "write": ({"line": STRING}, NONE, "sigil_log_write"),
    },
    "std.numbers.math": {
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
_PRIVATE_MODULES = (
    "std.files.archive.shared std.formats.binary std.data.collections std.files.digest std.files.gzip std.network.http.messages std.network.http.wire "
    "std.numbers.linalg std.system.log std.numbers.matrix std.formats.regex std.data.sqlite std.language.testing std.language.weak"
).split()
# Natives that only the Sigil file of their module calls, because they need default values or back a method.
_PRIVATE_NATIVES = frozenset(
    {
        ("std.files.fs", name)
        for name in (
            "overwrite_text",
            "overwrite_bytes",
            "replace_text",
            "replace_bytes",
            "open_file",
            "open_temporary",
            "stat_path",
            "stat_link",
            "make_one_dir",
            "make_all_dirs",
            "remove_empty_dir",
            "remove_tree",
        )
    }
    | {
        ("std.files.io", name)
        for name in _NATIVE_FUNCTIONS["std.files.io"]
        if name.startswith(("file_", "buffer_", "standard_"))
    }
    | {("std.files.path", "working_dir")}
    | {("std.chrono.time", name) for name in ("clock_monotonic", "clock_system", "ended_within")}
    | {("std.concurrent.tasks", "run_group")}
    | {("std.network.net", name) for name in ("peer_host", "peer_port", "append_bytes")}
    | {("std.chrono.date.zones", "zone_file")}
    | {("std.numbers.random", "system_seed"), ("std.formats.uuid", "random_bits")}
    | {("std.formats.encoding", name) for name in ("hex_bytes", "base64_text", "base64_bytes", "utf8_text")}
    | {("std.formats.csv", "text_between"), ("std.formats.document", "variant_at")}
    | {("std.network.http.blocking", name) for name in ("run", "call")}
    | {("std.network.http.server", name) for name in ("log_line", "is_open")}
    | {("std.data.collections.queues", "index_error")}
    | {("std.system.process", name) for name in ("start_child", "child_pipe", "read_all")}
    | {(module, name) for module in _PRIVATE_MODULES for name in _NATIVE_FUNCTIONS[module]}
)


# Natives that end the value of a `linear` or `affine` variable, which is their first argument.
FINISHING_NATIVES = frozenset({"sigil_stream_close", "sigil_listener_stop"})

# Natives whose result depends only on their arguments. A buffer of std.files.io is memory, so it counts as a value.
PURE_NATIVES = frozenset(
    qualified_codegen_name(module_name, name)
    for module_name, name in (
        *(("std.numbers.math", name) for name in _NATIVE_FUNCTIONS["std.numbers.math"]),
        *(("std.files.io", name) for name in _NATIVE_FUNCTIONS["std.files.io"] if name.startswith("buffer_")),
        *(("std.formats.encoding", name) for name in _NATIVE_FUNCTIONS["std.formats.encoding"]),
        *(("std.formats.binary", name) for name in _NATIVE_FUNCTIONS["std.formats.binary"]),
        *(("std.files.digest", name) for name in ("digest_of", "signed", "equal_bytes", "checksum")),
        *(("std.formats.regex", name) for name in _NATIVE_FUNCTIONS["std.formats.regex"]),
        *(("std.data.collections", name) for name in _NATIVE_FUNCTIONS["std.data.collections"]),
        *(("std.data.collections.queues", "index_error"), ("std.formats.csv", "text_between")),
        *(("std.formats.document", "variant_at"), ("std.language.weak", "identity_of")),
        *(("std.numbers.matrix", name) for name in _NATIVE_FUNCTIONS["std.numbers.matrix"]),
        *(("std.numbers.linalg", name) for name in _NATIVE_FUNCTIONS["std.numbers.linalg"]),
    )
)
_READS_BUFFER = frozenset(
    qualified_codegen_name("std.files.io", name) for name in ("buffer_text", "buffer_content", "buffer_size")
)


def changes_its_argument(native: str) -> bool:
    """Whether a native of PURE_NATIVES moves or changes its first argument."""
    if native == qualified_codegen_name("std.formats.binary", "append_bytes"):
        return True
    return native.startswith(qualified_codegen_name("std.files.io", "buffer_")) and native not in _READS_BUFFER


def _blocks(module_name: str, name: str) -> bool:
    """Whether the native stops the calling thread, so async code cannot reach it."""
    if module_name == "std.files.fs":
        return name != "current_dir"  # The system answers it from memory.
    if module_name == "std.network.http.blocking":
        return name == "run"
    if module_name in {"std.files.gzip", "std.files.archive.shared"}:
        return name in {"open_file", "open_part"}
    if module_name == "std.data.sqlite":
        return name == "now"
    if module_name == "std.files.digest":
        return name == "scrypt"  # It works for a tenth of a second.
    return module_name == "std.files.io" and name.startswith("file_") and name != "file_is_terminal"


# The natives that need OpenSSL, each with the form for a call without TLS and its first parameter of TLS.
_WITHOUT_TLS = {"sigil_tls_connect": ("sigil_net_connect", 2), "sigil_tls_listen": ("sigil_net_listen", 3)}


def called_form(native: FunctionSymbol, omitted: Sequence[bool]) -> FunctionSymbol:
    """The form of a native that a call uses: one that names no parameter of TLS does not link OpenSSL.

    Both forms take the same arguments. A native that is used as a value is never here, so it keeps the form with TLS.
    """
    plain, first = _WITHOUT_TLS.get(str(native.native_intrinsic), ("", 0))
    return replace(native, native_intrinsic=plain) if plain and all(omitted[first:]) else native


def result_member(codegen_name: str, signature: FunctionType, given: Sequence[SemanticType | None]) -> SemanticType:
    """The result of a call: a function that takes a list or a matrix can give the same kind of value back.

    The result stays a Union when the types of the arguments do not say which member it is.
    """
    kinds = [given[signature.parameter_names.index(parameter)] for parameter in _DECIDED_BY.get(codegen_name, ())]
    if not kinds or any(kind is None or isinstance(kind, (UnionType, JunctionType, UnknownType)) for kind in kinds):
        return signature.returns
    returns = signature.returns
    union = returns.success if isinstance(returns, ResultType) else returns
    member: SemanticType = FLOAT64
    if isinstance(kinds[0], CollectionType):
        member = CollectionType("list", FLOAT64)
    elif isinstance(kinds[0], MatrixType):
        narrow = MatrixType(FLOAT32)
        keeps = narrow in component_types(union) and all(kind == narrow for kind in kinds)
        member = narrow if keeps else MatrixType(FLOAT64)
    return ResultType(member, returns.error) if isinstance(returns, ResultType) else member


# The last parameters of some natives have a default.
_NO = ASTNode(ASTType.BOOLEAN_LITERAL, "false")
_NOT_GIVEN = ASTNode(ASTType.STRING_LITERAL, "")
_DEFAULTS = {
    ("std.files.io", "write_bytes"): (_NO,),
    ("std.files.io", "write_text"): (_NO,),
    ("std.network.net", "connect"): (_NO, _NOT_GIVEN),
    ("std.network.net", "listen"): (_NO, _NOT_GIVEN, _NOT_GIVEN),
}


def _defaults(module_name: str, name: str, count: int) -> tuple[ASTNode | None, ...]:
    """The defaults of a native.

    A function in the .sl file could have it too, but every program that imports std.files.io would then link libuv.
    """
    last = _DEFAULTS.get((module_name, name), ())
    return (*(None,) * (count - len(last)), *last) if last else ()


def _type_parameters(signature: FunctionType) -> tuple[str, ...]:
    parts = component_types(signature)
    return tuple(sorted({part.name for part in parts if isinstance(part, TypeParameterType)}))


def standard_functions(module_name: str) -> tuple[FunctionSymbol, ...]:
    symbols = []
    for name, (parameters, returns, lowering) in _NATIVE_FUNCTIONS.get(module_name, {}).items():
        effects = frozenset({"Blocking"} if _blocks(module_name, name) else ())
        defaults = _defaults(module_name, name, len(parameters))
        signature = FunctionType(
            name, tuple(parameters.values()), returns, tuple(parameters), defaults=defaults, effects=effects
        )
        symbols.append(
            FunctionSymbol(
                name,
                signature,
                signature=signature,
                type_parameters=_type_parameters(signature),
                codegen_name=qualified_codegen_name(module_name, name),
                native_intrinsic=lowering,
                is_private_native=(module_name, name) in _PRIVATE_NATIVES,
            )
        )
    return tuple(symbols)


_PRIVATE_HANDLES = {
    "std.files.io": (FILE_HANDLE,),
    "std.files.gzip": (GZIP_STREAM,),
    "std.files.digest": (DIGEST_STATE,),
    "std.language.weak": (WEAK_CELL,),
    "std.files.archive.shared": (FILE_HANDLE, ARCHIVE_PACKER),
}


def standard_types(module_name: str) -> tuple[HandleSymbol, ...]:
    if module_name in _PRIVATE_HANDLES:
        return tuple(
            HandleSymbol(handle.kind, handle, codegen_name=handle.name, is_private_native=True)
            for handle in _PRIVATE_HANDLES[module_name]
        )
    if module_name == "std.formats.json":
        return (HandleSymbol("Json", JSON, codegen_name=JSON.name),)
    if module_name == "std.network.net":
        return tuple(
            HandleSymbol(handle.kind, handle, codegen_name=handle.name) for handle in (TCP_STREAM, TCP_LISTENER)
        )
    if module_name == "std.system.process":
        return tuple(HandleSymbol(handle.kind, handle, codegen_name=handle.name) for handle in (CHILD, PIPE))
    if module_name == "std.concurrent.worker":
        handles = (WorkerType(TypeParameterType("R")), SenderType(_T), ReceiverType(_T))
        return tuple(
            HandleSymbol(
                handle.kind,
                handle,
                codegen_name=qualified_codegen_name(module_name, handle.kind),
                type_parameters=_type_parameters(FunctionType("handle", (handle,))),
            )
            for handle in handles
        )
    if module_name == "std.data.sqlite":
        return (
            HandleSymbol("Value", DATABASE_VALUE, codegen_name=qualified_codegen_name(module_name, "Value")),
            HandleSymbol("Row", DATABASE_ROW, codegen_name=qualified_codegen_name(module_name, "Row")),
            *(
                HandleSymbol(name, kind, codegen_name=qualified_codegen_name(module_name, name), is_private_native=True)
                for name, kind in (
                    ("Connection", DATABASE_CONNECTION),
                    ("Request", DATABASE_REQUEST),
                    ("Given", _GIVEN_VALUE),
                    ("Values", DATABASE_GIVEN),
                )
            ),
        )
    if module_name == "std.system.shared":
        return (HandleSymbol(SHARED_BUFFER.kind, SHARED_BUFFER, codegen_name=SHARED_BUFFER.name),)
    return ()
