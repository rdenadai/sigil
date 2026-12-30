"""Natives of std.formats."""

from __future__ import annotations

from src.analyzer.standard.shared import APPEND_BYTES, BYTES, INDICES, Names, Natives, Handles, T
from src.analyzer.symbols import qualified_codegen_name
from src.analyzer.types import (
    BOOL,
    FLOAT64,
    INT32,
    INT64,
    JSON,
    STRING,
    CollectionType,
    OptionType,
    RecordType,
    ResultType,
)

REGEX_ERROR = RecordType(qualified_codegen_name("std.formats.regex", "RegexError"))
_PROGRAM = CollectionType("list", INT32)

FUNCTIONS: Natives = {
    "std.formats.uuid": {"random_bits": ({}, INT64, "sigil_entropy_uuid")},
    # The Err of a native that reads a text is the position of what is wrong. encoding.sl writes the message.
    "std.formats.encoding": {
        "utf8": ({"text": STRING}, BYTES, "sigil_string_encode_utf8"),
        "from_utf8_lossy": ({"data": BYTES}, STRING, "sigil_string_decode_utf8"),
        "hex": ({"data": BYTES}, STRING, "sigil_encoding_hex"),
        "hex_bytes": ({"text": STRING}, ResultType(BYTES, INT64), "sigil_encoding_from_hex"),
        "base64_text": ({"data": BYTES, "url": BOOL}, STRING, "sigil_encoding_base64"),
        "base64_bytes": ({"text": STRING, "url": BOOL}, ResultType(BYTES, INT64), "sigil_encoding_from_base64"),
        "utf8_text": ({"data": BYTES}, ResultType(STRING, INT64), "sigil_encoding_from_utf8"),
    },
    # The variant of an enum without fields in this place, or None after the last one.
    "std.formats.document": {"variant_at": ({"place": INT64}, OptionType(T), "sigil_enum_variant_at")},
    # The text of the bytes from `start` up to `end`, without a copy of them in a list of its own.
    "std.formats.csv": {
        "text_between": ({"data": BYTES, "start": INT64, "end": INT64}, STRING, "sigil_string_decode_part")
    },
    # A compiled pattern is a list of numbers, and so are the places of its matches: see src/runtime/regex/.
    "std.formats.regex": {
        "parse_program": ({"pattern": STRING}, ResultType(_PROGRAM, REGEX_ERROR), "sigil_regex_parse"),
        "compile_program": ({"pattern": STRING}, _PROGRAM, "sigil_regex_compile"),
        "matches": ({"program": _PROGRAM, "text": STRING}, BOOL, "sigil_regex_match"),
        "places": ({"program": _PROGRAM, "text": STRING, "most": INT64}, INDICES, "sigil_regex_places"),
        "blocks": ({"found": INDICES, "stride": INT64}, CollectionType("list", INDICES), "sigil_regex_blocks"),
        "part": ({"text": STRING, "start": INT64, "end": INT64}, STRING, "sigil_regex_part"),
        "replaced": ({"program": _PROGRAM, "text": STRING, "with": STRING}, STRING, "sigil_regex_replace"),
        "group_named": ({"program": _PROGRAM, "name": STRING}, INT64, "sigil_regex_group_named"),
        "group_numbered": ({"program": _PROGRAM, "number": INT64}, INT64, "sigil_regex_group_numbered"),
    },
    # `bits` has the number in its lowest `bytes`, 4 or 8. `part_of` stays inside the list.
    "std.formats.binary": {
        "float_bits": ({"value": FLOAT64, "bytes": INT64}, INT64, "sigil_encoding_float_bits"),
        "float_of": ({"bits": INT64, "bytes": INT64}, FLOAT64, "sigil_encoding_float_of"),
        "part_of": ({"data": BYTES, "start": INT64, "count": INT64}, BYTES, "sigil_encoding_part"),
        "append_bytes": APPEND_BYTES,
    },
}
PRIVATE: Names = frozenset(
    {("std.formats.uuid", "random_bits"), ("std.formats.document", "variant_at"), ("std.formats.csv", "text_between")}
    | {("std.formats.encoding", name) for name in ("hex_bytes", "base64_text", "base64_bytes", "utf8_text")}
    | {(module, name) for module in ("std.formats.regex", "std.formats.binary") for name in FUNCTIONS[module]}
)
PURE: Names = frozenset(
    (module, name) for module, entries in FUNCTIONS.items() if module != "std.formats.uuid" for name in entries
)
HANDLES: Handles = {"std.formats.json": (("Json", JSON, JSON.name),)}
