"""Types, purity, and linking of `std.time`.

Coverage program: docs/examples/02-intermediate/25-time.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.main import runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.time as time\nimport std.worker as worker\nfrom std.time import Duration, Instant, Timestamp\n\n"


@pytest.mark.parametrize(
    ("expression", "message"),
    [
        ("time.monotonic() < time.now()", "Cannot compare Instant with Timestamp"),
        ("time.now().since(time.monotonic())", "Argument 1 expects Timestamp, got Instant"),
        ("time.monotonic().since(time.now())", "Argument 1 expects Instant, got Timestamp"),
        ("time.now() == time.monotonic()", "Cannot compare Timestamp with Instant"),
        ("time.seconds(1) + 1", "Argument 1 expects Duration, got int32"),
        ("time.nanoseconds(1.5)", "Argument 1 expects int64, got float32"),
        ("time.clock_system()", "Unknown member 'clock_system'"),
    ],
)
def test_units_and_clocks_do_not_mix(tmp_path: Path, expression: str, message: str) -> None:
    assert message in errors(tmp_path, f"{IMPORTS}fn main() -> None:\n    let value = {expression}\n")


@pytest.mark.parametrize(
    "expression",
    ["time.now() > time.now()", "time.monotonic().elapsed() > time.seconds(1)", "early.elapsed() > time.seconds(1)"],
)
def test_reading_a_clock_is_not_pure(tmp_path: Path, expression: str) -> None:
    program = (
        f"{IMPORTS}pure fn late(early: Instant) -> bool:\n    return {expression}\n\nfn main() -> None:\n    print(1)\n"
    )
    assert "works outside of the program" in errors(tmp_path, program)


def test_a_pure_function_computes_with_durations(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        f"{IMPORTS}pure fn late(start: Timestamp, now: Timestamp) -> bool:\n"
        "    return now.since(start) > time.minutes(1) + time.seconds(30).times(2)\n\nfn main() -> None:\n    print(1)\n",
    )


def test_a_duration_does_not_go_to_a_worker(tmp_path: Path) -> None:
    program = (
        f"{IMPORTS}fn wait(length: Duration) -> int32:\n    return 1\n\n"
        "fn main() -> None:\n    let started = worker.spawn(wait, time.seconds(1))\n"
    )
    assert "Duration" in errors(tmp_path, program)


@pytest.mark.parametrize("waits", [False, True])
def test_only_a_program_that_sleeps_links_the_event_loop(tmp_path: Path, waits: bool) -> None:
    body = "    let task = time.sleep(time.seconds(1))\n" if waits else "    print(time.monotonic().elapsed())\n"
    graph, analyses = analyze(tmp_path, f"import std.time as time\n\nfn main() -> None:\n{body}")
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    used = {name for name, value in options.items() if value}
    assert used == {"environment"} | ({"async_runtime", "event_loop"} if waits else set())
