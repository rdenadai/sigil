"""Natives of std.files."""

from __future__ import annotations

from src.analyzer.standard.shared import (
    BYTES,
    Defaults,
    Entries,
    FILE_HANDLE,
    FILE_INFO,
    Handles,
    IO_ERROR,
    NO,
    Names,
    Natives,
    handles,
    io_result,
)
from src.analyzer.symbols import qualified_codegen_name
from src.analyzer.types import (
    ArchivePackerType,
    BOOL,
    BYTE,
    INT32,
    INT64,
    NONE,
    STRING,
    CollectionType,
    DigestStateType,
    GzipStreamType,
    IteratorType,
    OptionType,
    ResultType,
    SemanticType,
    TaskType,
)

ARCHIVE_PACKER = ArchivePackerType(qualified_codegen_name("std.files.archive.shared", "Packer"))
DIGEST_STATE = DigestStateType(qualified_codegen_name("std.files.digest", "State"))
GZIP_STREAM = GzipStreamType(qualified_codegen_name("std.files.gzip", "Stream"))


def _io_task(success: SemanticType) -> TaskType:
    return TaskType(ResultType(success, IO_ERROR))


_FILE: dict[str, SemanticType] = {"source": FILE_HANDLE}
# What File and Buffer share. The natives of a File block, so each has an entry of its own.
_STREAM_FUNCTIONS: Entries = {
    "read": ({**_FILE, "count": INT32}, io_result(OptionType(BYTES)), "sigil_file_read"),
    "read_line": (_FILE, io_result(OptionType(STRING)), "sigil_file_read_line"),
    "read_text": (_FILE, io_result(STRING), "sigil_file_read_text"),
    "read_bytes": (_FILE, io_result(BYTES), "sigil_file_read_bytes"),
    "read_exact": ({**_FILE, "count": INT64}, io_result(BYTES), "sigil_file_read_exact"),
    "lines": (_FILE, IteratorType(STRING), "sigil_file_lines"),
    "write": ({**_FILE, "text": STRING}, io_result(NONE), "sigil_file_write"),
    "write_line": ({**_FILE, "text": STRING}, io_result(NONE), "sigil_file_write_line"),
    "write_bytes": ({**_FILE, "data": BYTES}, io_result(NONE), "sigil_file_write_bytes"),
}

FUNCTIONS: Natives = {
    "std.files.io": {
        "read_line": ({}, _io_task(OptionType(STRING)), "sigil_io_read_line"),
        "read_bytes": ({"path": STRING}, _io_task(BYTES), "sigil_io_read_bytes"),
        "read_text": ({"path": STRING}, _io_task(STRING), "sigil_io_read_text"),
        "write_bytes": ({"path": STRING, "data": BYTES, "atomic": BOOL}, _io_task(NONE), "sigil_io_write_bytes"),
        "write_text": ({"path": STRING, "text": STRING, "atomic": BOOL}, _io_task(NONE), "sigil_io_write_text"),
        **{f"file_{name}": entry for name, entry in _STREAM_FUNCTIONS.items()},
        "file_flush": (_FILE, io_result(NONE), "sigil_file_flush"),
        "file_sync": (_FILE, io_result(NONE), "sigil_file_sync"),
        "file_position": (_FILE, io_result(INT64), "sigil_file_position"),
        "file_seek": ({**_FILE, "position": INT64}, io_result(NONE), "sigil_file_seek"),
        "file_size": (_FILE, io_result(INT64), "sigil_file_size"),
        "file_truncate": ({**_FILE, "size": INT64}, io_result(NONE), "sigil_file_truncate"),
        "file_close": (_FILE, io_result(NONE), "sigil_file_close"),
        "file_is_terminal": (_FILE, BOOL, "sigil_file_is_terminal"),
        "standard_file": ({"descriptor": INT32}, FILE_HANDLE, "sigil_file_standard"),
        **{f"buffer_{name}": entry for name, entry in _STREAM_FUNCTIONS.items()},
        "buffer_new": ({"text": STRING}, FILE_HANDLE, "sigil_file_memory"),
        "buffer_text": (_FILE, io_result(STRING), "sigil_file_memory_text"),
        "buffer_content": (_FILE, BYTES, "sigil_file_memory_bytes"),
        "buffer_size": (_FILE, INT64, "sigil_file_memory_size"),
        "buffer_clear": (_FILE, NONE, "sigil_file_memory_clear"),
    },
    "std.files.archive.shared": {
        "open_file": ({"path": STRING, "how": INT32}, io_result(FILE_HANDLE), "sigil_fs_open_file"),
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
            io_result(FILE_HANDLE),
            "sigil_archive_open_part",
        ),
        "can_lock": ({}, BOOL, "sigil_archive_can_lock"),
        "packer_new": (
            {"level": INT32, "password": STRING, "salt": BYTES},
            ARCHIVE_PACKER,
            "sigil_archive_packer_new",
        ),
        "packer_crc": ({"packer": ARCHIVE_PACKER}, INT64, "sigil_archive_packer_crc"),
        "pack": ({"packer": ARCHIVE_PACKER, "data": BYTES, "last": BOOL}, BYTES, "sigil_archive_pack"),
    },
    "std.files.digest": {
        "digest_of": ({"kind": INT32, "data": BYTES}, BYTES, "sigil_digest_of"),
        "signed": ({"key": BYTES, "data": BYTES}, BYTES, "sigil_digest_hmac_sha256"),
        "equal_bytes": ({"first": BYTES, "second": BYTES}, BOOL, "sigil_digest_same"),
        "checksum": ({"data": BYTES}, INT64, "sigil_digest_crc32"),
        "state_new": ({"kind": INT32}, DIGEST_STATE, "sigil_digest_state_new"),
        "state_add": ({"state": DIGEST_STATE, "data": BYTES}, NONE, "sigil_digest_add"),
        "state_finish": ({"state": DIGEST_STATE}, BYTES, "sigil_digest_finish"),
        "new_salt": ({}, BYTES, "sigil_password_salt"),
        "scrypt": (
            {"password": BYTES, "salt": BYTES, "cost": INT32, "block": INT32, "lanes": INT32},
            BYTES,
            "sigil_password_scrypt",
        ),
    },
    "std.files.gzip": {
        "open_file": ({"path": STRING, "how": INT32}, io_result(FILE_HANDLE), "sigil_fs_open_file"),
        "stream_new": ({}, GZIP_STREAM, "sigil_gzip_stream_new"),
        "pack": ({"stream": GZIP_STREAM, "data": BYTES, "last": BOOL, "level": INT32}, BYTES, "sigil_gzip_pack"),
        "unpack": ({"stream": GZIP_STREAM, "data": BYTES, "limit": INT64}, BYTES, "sigil_gzip_unpack"),
        "problem": ({"stream": GZIP_STREAM, "ended": BOOL}, INT32, "sigil_gzip_problem"),
        "layer": ({"file": FILE_HANDLE, "level": INT32}, NONE, "sigil_gzip_layer"),
    },
    "std.files.fs": {
        "read_text": ({"path": STRING}, io_result(STRING), "sigil_fs_read_text"),
        "read_bytes": ({"path": STRING}, io_result(BYTES), "sigil_fs_read_bytes"),
        "read_lines": ({"path": STRING}, io_result(CollectionType("list", STRING)), "sigil_fs_read_lines"),
        "overwrite_text": ({"path": STRING, "text": STRING}, io_result(NONE), "sigil_fs_write_text"),
        "overwrite_bytes": ({"path": STRING, "data": BYTES}, io_result(NONE), "sigil_fs_write_bytes"),
        "replace_text": ({"path": STRING, "text": STRING}, io_result(NONE), "sigil_fs_replace_text"),
        "replace_bytes": ({"path": STRING, "data": BYTES}, io_result(NONE), "sigil_fs_replace_bytes"),
        "append_text": ({"path": STRING, "text": STRING}, io_result(NONE), "sigil_fs_append_text"),
        "list_dir": ({"path": STRING}, io_result(CollectionType("list", STRING)), "sigil_fs_list_dir"),
        "rename": ({"source": STRING, "target": STRING}, io_result(NONE), "sigil_fs_rename"),
        "copy": ({"source": STRING, "target": STRING}, io_result(NONE), "sigil_fs_copy"),
        "remove": ({"path": STRING}, io_result(NONE), "sigil_fs_remove"),
        "make_link": ({"target": STRING, "path": STRING}, io_result(NONE), "sigil_fs_make_link"),
        "read_link": ({"path": STRING}, io_result(STRING), "sigil_fs_read_link"),
        "set_mode": ({"path": STRING, "mode": INT32}, io_result(NONE), "sigil_fs_set_mode"),
        "temp_dir": ({}, io_result(STRING), "sigil_fs_temp_dir"),
        "current_dir": ({}, io_result(STRING), "sigil_fs_current_dir"),
        "open_temporary": ({}, io_result(FILE_HANDLE), "sigil_fs_open_temporary"),
        "open_file": ({"path": STRING, "how": INT32}, io_result(FILE_HANDLE), "sigil_fs_open_file"),
        "stat_path": ({"path": STRING}, io_result(FILE_INFO), "sigil_fs_stat_path"),
        "stat_link": ({"path": STRING}, io_result(FILE_INFO), "sigil_fs_stat_link"),
        "make_one_dir": ({"path": STRING}, io_result(NONE), "sigil_fs_make_one_dir"),
        "make_all_dirs": ({"path": STRING}, io_result(NONE), "sigil_fs_make_all_dirs"),
        "remove_empty_dir": ({"path": STRING}, io_result(NONE), "sigil_fs_remove_empty_dir"),
        "remove_tree": ({"path": STRING}, io_result(NONE), "sigil_fs_remove_tree"),
    },
    # std.files.fs imports std.files.path, so std.files.path has an entry of its own for what both need.
    "std.files.path": {"working_dir": ({}, io_result(STRING), "sigil_fs_current_dir")},
}
_MODULES_OF_PRIVATE = ("std.files.archive.shared", "std.files.digest", "std.files.gzip")
PRIVATE: Names = frozenset(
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
        for name in FUNCTIONS["std.files.io"]
        if name.startswith(("file_", "buffer_", "standard_"))
    }
    | {("std.files.path", "working_dir")}
    | {(module, name) for module in _MODULES_OF_PRIVATE for name in FUNCTIONS[module]}
)
# A buffer of std.files.io is memory, so it counts as a value.
PURE: Names = frozenset(
    {("std.files.io", name) for name in FUNCTIONS["std.files.io"] if name.startswith("buffer_")}
    | {("std.files.digest", name) for name in ("digest_of", "signed", "equal_bytes", "checksum")}
)
BLOCKING: Names = frozenset(
    # The system answers `current_dir` from memory.
    {("std.files.fs", name) for name in FUNCTIONS["std.files.fs"] if name != "current_dir"}
    | {
        ("std.files.io", name)
        for name in FUNCTIONS["std.files.io"]
        if name.startswith("file_") and name != "file_is_terminal"
    }
    | {("std.files.gzip", "open_file")}
    | {("std.files.archive.shared", name) for name in ("open_file", "open_part")}
    | {("std.files.digest", "scrypt")}  # It works for a tenth of a second.
)
# A function in the .sl file could have these too, but every program that imports std.files.io would then link libuv.
DEFAULTS: Defaults = {
    ("std.files.io", "write_bytes"): (NO,),
    ("std.files.io", "write_text"): (NO,),
}
PRIVATE_HANDLES: Handles = {
    "std.files.io": handles(FILE_HANDLE),
    "std.files.gzip": handles(GZIP_STREAM),
    "std.files.digest": handles(DIGEST_STATE),
    "std.files.archive.shared": handles(FILE_HANDLE, ARCHIVE_PACKER),
}
