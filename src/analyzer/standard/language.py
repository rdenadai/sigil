"""Natives of std.language."""

from __future__ import annotations

from src.analyzer.standard.shared import Names, Natives, Handles, T, handles
from src.analyzer.symbols import qualified_codegen_name
from src.analyzer.types import BOOL, FLOAT64, INT32, INT64, NONE, OptionType, WeakCellType

WEAK_CELL = WeakCellType(qualified_codegen_name("std.language.weak", "Cell"))

FUNCTIONS: Natives = {
    # The answers to the operations of the effect std.language.testing.Draw. Only the handler that the compiler puts
    # around an explicit generator of a test calls them.
    "std.language.testing": {
        "allow_cycles": ({}, NONE, "sigil_test_allow_cycles"),
        "draw_int32": ({"low": INT32, "high": INT32}, INT32, "sigil_draw_int32"),
        "draw_int64": ({"low": INT64, "high": INT64}, INT64, "sigil_draw_int64"),
        "draw_float64": ({"low": FLOAT64, "high": FLOAT64}, FLOAT64, "sigil_draw_float64"),
        "draw_bool": ({}, BOOL, "sigil_draw_bool"),
        "draw_size": ({}, INT32, "sigil_draw_size"),
        "draw_choice": ({"count": INT32}, INT32, "sigil_draw_choice"),
    },
    "std.language.weak": {
        "cell_of": ({"object": T}, WEAK_CELL, "sigil_weak_cell_of"),
        "object_of": ({"cell": WEAK_CELL}, OptionType(T), "sigil_weak_object"),
        "identity_of": ({"cell": WEAK_CELL}, INT64, "sigil_weak_identity"),
    },
}
PRIVATE: Names = frozenset(
    (module, name) for module, entries in FUNCTIONS.items() for name in entries if name != "allow_cycles"
)
PURE: Names = frozenset({("std.language.weak", "identity_of")})
PRIVATE_HANDLES: Handles = {"std.language.weak": handles(WEAK_CELL)}
