"""Natives of std.network, and the forms of them that need no OpenSSL."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from src.analyzer.standard.shared import (
    Defaults,
    NO,
    NOT_GIVEN,
    APPEND_BYTES,
    BYTES,
    FILE_HANDLE,
    FILE_INFO,
    Names,
    Natives,
    Handles,
    io_result,
    handles,
)
from src.analyzer.symbols import qualified_codegen_name, FunctionSymbol
from src.analyzer.types import (
    BOOL,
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
    TcpListenerType,
    TcpStreamType,
)

NET_ERROR = RecordType(qualified_codegen_name("std.network.net", "NetError"))
TCP_STREAM = TcpStreamType(qualified_codegen_name("std.network.net", "TcpStream"))
TCP_LISTENER = TcpListenerType(qualified_codegen_name("std.network.net", "TcpListener"))


def _net_task(success: SemanticType) -> TaskType:
    return TaskType(ResultType(success, NET_ERROR))


FUNCTIONS: Natives = {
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
        "append_bytes": APPEND_BYTES,
        "port": ({"listener": TCP_LISTENER}, INT32, "sigil_listener_port"),
        "stop": ({"listener": TCP_LISTENER}, NONE, "sigil_listener_stop"),
        "read": ({"stream": TCP_STREAM, "count": INT32}, _net_task(OptionType(BYTES)), "sigil_stream_read"),
        "write": ({"stream": TCP_STREAM, "data": BYTES}, _net_task(NONE), "sigil_stream_write"),
        "close": ({"stream": TCP_STREAM}, _net_task(NONE), "sigil_stream_close"),
    },
    "std.network.http.wire": {
        "line_end": ({"data": BYTES, "start": INT64}, INT64, "sigil_http_line_end"),
        "append_bytes": APPEND_BYTES,
        "text_between": ({"data": BYTES, "start": INT64, "end": INT64}, STRING, "sigil_string_decode_part"),
        "is_silent": ({"stream": TCP_STREAM}, BOOL, "sigil_stream_is_silent"),
        "is_secure": ({"stream": TCP_STREAM}, BOOL, "sigil_stream_is_secure"),
    },
    # As in std.files.io and std.files.fs, but async code can call them.
    "std.network.http.messages": {
        "file_details": ({"path": STRING}, io_result(FILE_INFO), "sigil_fs_stat_path"),
        "open_file": ({"path": STRING, "how": INT32}, io_result(FILE_HANDLE), "sigil_fs_open_file"),
        "size_of": ({"source": FILE_HANDLE}, io_result(INT64), "sigil_file_size"),
        "read_part": ({"source": FILE_HANDLE, "count": INT32}, io_result(OptionType(BYTES)), "sigil_file_read"),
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
}
PRIVATE: Names = frozenset(
    {("std.network.net", name) for name in ("peer_host", "peer_port", "append_bytes")}
    | {(module, name) for module, entries in FUNCTIONS.items() if module != "std.network.net" for name in entries}
)
BLOCKING: Names = frozenset({("std.network.http.blocking", "run")})
DEFAULTS: Defaults = {
    ("std.network.net", "connect"): (NO, NOT_GIVEN),
    ("std.network.net", "listen"): (NO, NOT_GIVEN, NOT_GIVEN),
}
HANDLES: Handles = {"std.network.net": handles(TCP_STREAM, TCP_LISTENER)}
# The natives that need OpenSSL, each with the form for a call without TLS and its first parameter of TLS.
_WITHOUT_TLS = {"sigil_tls_connect": ("sigil_net_connect", 2), "sigil_tls_listen": ("sigil_net_listen", 3)}


def called_form(native: FunctionSymbol, omitted: Sequence[bool]) -> FunctionSymbol:
    """The form of a native that a call uses: one that names no parameter of TLS does not link OpenSSL.

    Both forms take the same arguments. A native that is used as a value is never here, so it keeps the form with TLS.
    """
    plain, first = _WITHOUT_TLS.get(str(native.native_intrinsic), ("", 0))
    return replace(native, native_intrinsic=plain) if plain and all(omitted[first:]) else native
