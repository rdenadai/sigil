"""Natives of std.chrono."""

from __future__ import annotations

from src.analyzer.standard.shared import BYTES, DURATION, Names, Natives, T
from src.analyzer.types import BOOL, INT64, NONE, STRING, TaskType

FUNCTIONS: Natives = {
    "std.chrono.time": {
        "clock_monotonic": ({}, INT64, "sigil_clock_monotonic"),
        "clock_system": ({}, INT64, "sigil_clock_system"),
        "sleep": ({"duration": DURATION}, TaskType(NONE), "sigil_io_sleep_for"),
        "ended_within": ({"work": TaskType(T), "limit": DURATION}, BOOL, "sigil_io_ended_within"),
    },
    "std.chrono.date.zones": {"zone_file": ({"path": STRING}, BYTES, "sigil_clock_zone_file")},
}
PRIVATE: Names = frozenset(
    {("std.chrono.time", name) for name in ("clock_monotonic", "clock_system", "ended_within")}
    | {("std.chrono.date.zones", "zone_file")}
)
