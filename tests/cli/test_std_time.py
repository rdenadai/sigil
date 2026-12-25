"""Types, purity, and linking of `std.chrono.time`.

Coverage programs: docs/examples/02-intermediate/25-time.sl and docs/examples/04-expert/21h-time-limits.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts, runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.chrono.time as time\nimport std.concurrent.worker as worker\nfrom std.chrono.time import Duration, Instant, Timestamp\n\n"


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
        ("time.ended_within(time.sleep(time.seconds(1)), time.seconds(1))", "Unknown member 'ended_within'"),
        ("time.timeout(time.seconds(1), time.seconds(1))", "Could not infer type parameter 'T'"),
        ("time.timeout(time.sleep(time.seconds(1)), 5)", "Argument 2 expects Duration, got int32"),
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


def test_timeout_keeps_the_type_of_the_work(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        "import std.network.net as net\nimport std.chrono.time as time\nfrom std.network.net import NetError, TcpStream\n"
        "from std.chrono.time import TimeoutError\n\nasync fn answer(client: TcpStream) -> Result[None, Error]:\n"
        "    let work: Task[Result[Result[Option[list[byte]], NetError], TimeoutError]] = "
        "time.timeout(net.read(client, 10), limit=time.seconds(1))\n"
        "    let data: Option[list[byte]] = try try await work\n"
        "    let slept: None = try await time.timeout(time.sleep(time.seconds(1)), time.seconds(2))\n"
        "    return Ok(None)\n\nfn main() -> None:\n    print(1)\n",
    )


@pytest.mark.parametrize("wait", ["", "time.sleep(time.seconds(1))", "time.timeout(early, time.seconds(1))"])
def test_only_a_program_that_waits_links_the_event_loop(tmp_path: Path, wait: str) -> None:
    waits = wait != ""
    body = "    print(time.monotonic().elapsed())\n"
    if waits:
        body = f"    let early = time.sleep(time.seconds(1))\n    let task = {wait}\n"
    graph, analyses = analyze(tmp_path, f"import std.chrono.time as time\n\nfn main() -> None:\n{body}")
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    assert options == (RuntimeParts(async_runtime=True, event_loop=True) if waits else RuntimeParts(environment=True))
