"""Natives of std.system."""

from __future__ import annotations

from src.analyzer.standard.shared import BYTES, DURATION, Entries, Handles, Names, Natives, handles
from src.analyzer.symbols import qualified_codegen_name
from src.analyzer.types import (
    BYTE,
    FLOAT64,
    INT32,
    INT64,
    NONE,
    STRING,
    ChildType,
    CollectionType,
    MapType,
    OptionType,
    PipeType,
    RecordType,
    ResultType,
    SemanticType,
    SharedBufferType,
    TaskType,
)

PROCESS_ERROR = RecordType(qualified_codegen_name("std.system.process", "ProcessError"))
SHARED_ERROR = RecordType(qualified_codegen_name("std.system.shared", "SharedError"))
EXIT_STATUS = RecordType(qualified_codegen_name("std.system.process", "ExitStatus"))
CHILD = ChildType(qualified_codegen_name("std.system.process", "Child"))
PIPE = PipeType(qualified_codegen_name("std.system.process", "Pipe"))
SHARED_BUFFER = SharedBufferType(qualified_codegen_name("std.system.shared", "SharedBuffer"))
_AT: dict[str, SemanticType] = {"buffer": SHARED_BUFFER, "offset": INT64}


def _process_task(success: SemanticType) -> TaskType:
    return TaskType(ResultType(success, PROCESS_ERROR))


def _shared_functions() -> Entries:
    """The natives of std.system.shared: each view and atomic exists once per number type."""
    created = ResultType(SHARED_BUFFER, SHARED_ERROR)
    functions: dict[str, tuple[dict[str, SemanticType], SemanticType]] = {
        "create": ({"name": STRING, "size": INT64}, created),
        "open": ({"name": STRING}, created),
        "unlink": ({"name": STRING}, ResultType(NONE, SHARED_ERROR)),
        "allocate": ({"size": INT64}, created),
        "size": ({"buffer": SHARED_BUFFER}, INT64),
        "read_bytes": ({**_AT, "count": INT64}, BYTES),
        "write_bytes": ({**_AT, "data": BYTES}, NONE),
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


FUNCTIONS: Natives = {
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
        "read": ({"pipe": PIPE, "count": INT32}, _process_task(OptionType(BYTES)), "sigil_stream_read"),
        "read_all": ({"pipe": PIPE}, _process_task(BYTES), "sigil_stream_read_all"),
        "write": ({"pipe": PIPE, "data": BYTES}, _process_task(NONE), "sigil_stream_write"),
        "close": ({"pipe": PIPE}, _process_task(NONE), "sigil_stream_close"),
        "id": ({}, INT32, "sigil_process_id"),
        "exit": ({"code": INT32}, NONE, "sigil_process_exit"),
        "wait_for_stop": ({}, TaskType(INT32), "sigil_process_wait_for_stop"),
        "finish_within": ({"limit": DURATION}, NONE, "sigil_process_finish_within"),
    },
    "std.system.shared": _shared_functions(),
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
}
PRIVATE: Names = frozenset(
    {("std.system.process", name) for name in ("start_child", "child_pipe", "read_all")}
    | {("std.system.log", name) for name in FUNCTIONS["std.system.log"]}
)
HANDLES: Handles = {"std.system.process": handles(CHILD, PIPE), "std.system.shared": handles(SHARED_BUFFER)}
