"""Natives of std.data, and the types of a database."""

from __future__ import annotations

from src.analyzer.standard.shared import BYTES, Entries, Handles, Names, Natives, T
from src.analyzer.symbols import qualified_codegen_name
from src.analyzer.types import (
    BOOL,
    FLOAT64,
    INT32,
    INT64,
    NONE,
    STRING,
    CollectionType,
    MapType,
    OptionType,
    SemanticType,
    SqliteConnectionType,
    SqliteRequestType,
    TaskType,
    UnionType,
)

DATABASE_CONNECTION = SqliteConnectionType(qualified_codegen_name("std.data.sqlite", "Connection"))
DATABASE_REQUEST = SqliteRequestType(qualified_codegen_name("std.data.sqlite", "Request"))
# What SQLite stores. A program can also write a bool, which becomes 0 or 1.
DATABASE_VALUE = OptionType(UnionType((INT64, FLOAT64, STRING, BYTES)))
DATABASE_ROW = MapType(STRING, DATABASE_VALUE)
_GIVEN_VALUE = OptionType(UnionType((BOOL, INT64, FLOAT64, STRING, BYTES)))
DATABASE_GIVEN = UnionType((CollectionType("list", _GIVEN_VALUE), MapType(STRING, _GIVEN_VALUE)))


def _sqlite_functions() -> Entries:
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
        "bind_bytes": ({**named, "value": BYTES}, NONE),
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
        "bytes_at": (place, BYTES),
    }
    return {name: (*signature, f"sigil_sqlite_{name}") for name, signature in functions.items()}


# Stops the program like an invalid list index does. Both modules of the collections with positions use it.
_INDEX_ERROR: Entries = {
    "index_error": ({"operation": STRING, "index": INT64, "length": INT64}, NONE, "sigil_index_error")
}

FUNCTIONS: Natives = {
    "std.data.sqlite": _sqlite_functions(),
    "std.data.collections.queues": {
        **_INDEX_ERROR,
        "can_heapify": ({"ranks": CollectionType("list", T)}, BOOL, "sigil_can_heapify"),
    },
    "std.data.collections": {
        **_INDEX_ERROR,
        "popcount": ({"bits": INT64}, INT64, "llvm.ctpop"),
        "hash_of": ({"value": T}, INT64, "sigil_value_hash"),
        "secret_hash_of": ({"value": T}, INT64, "sigil_value_secret_hash"),
        "values_equal": ({"left": T, "right": T}, BOOL, "sigil_values_equal"),
        # What `clone` gives. It ends the program for a type without a copy, whose collection has none either.
        "clone_of": ({"value": T}, T, "sigil_value_clone"),
        # Whether one reference holds an object, a list, or the object at an index of a list, and it is not frozen.
        "object_held_once": ({"value": T}, BOOL, "sigil_object_held_once"),
        "list_held_once": ({"values": CollectionType("list", T)}, BOOL, "sigil_list_held_once"),
        "item_held_once": (
            {"values": CollectionType("list", T), "index": INT64},
            BOOL,
            "sigil_item_held_once",
        ),
    },
}
PRIVATE: Names = frozenset((module, name) for module, entries in FUNCTIONS.items() for name in entries)
PURE: Names = frozenset(
    (module, name) for module in ("std.data.collections", "std.data.collections.queues") for name in FUNCTIONS[module]
)
BLOCKING: Names = frozenset({("std.data.sqlite", "now")})


def _named(name: str, kind: SemanticType) -> tuple[str, SemanticType, str]:
    return name, kind, qualified_codegen_name("std.data.sqlite", name)


HANDLES: Handles = {"std.data.sqlite": (_named("Value", DATABASE_VALUE), _named("Row", DATABASE_ROW))}
PRIVATE_HANDLES: Handles = {
    "std.data.sqlite": (
        _named("Connection", DATABASE_CONNECTION),
        _named("Request", DATABASE_REQUEST),
        _named("Given", _GIVEN_VALUE),
        _named("Values", DATABASE_GIVEN),
    )
}
