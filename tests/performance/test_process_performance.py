"""Measure `std.system.process` and `std.system.shared` separately from the cost of compiling.

Coverage programs: docs/examples/04-expert/21d-child-processes.sl and 21e-shared-memory.sl.
"""

import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program
from tests.e2e.process.programs import program
from tests.e2e.shared.programs import name
from tests.e2e.shared.programs import program as shared_program
from tests.performance.processor_time import cheapest, cpu_seconds

__all__ = ["name"]

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]


def timed(tmp_path: Path, source: str, expected: str, *, clock: Callable[[], float] = cpu_seconds) -> float:
    """Run a program and return its processor time with that of its children, or the time of another clock."""
    path = tmp_path / "program.sl"
    path.write_text(source)
    compilation = compile_program(path, tmp_path / "build")
    assert compilation.returncode == 0, compilation.stderr
    started = clock()
    result = subprocess.run([str(tmp_path / "build/program")], capture_output=True, text=True, check=False, timeout=30)
    elapsed = clock() - started
    assert (result.returncode, result.stdout) == (0, expected), result.stderr
    return elapsed


def test_starting_and_waiting_for_a_child_is_cheap(tmp_path: Path) -> None:
    source = program(
        "let failures = 0",
        "for i in 0..200:",
        "    let child = try await process.start('true')",
        "    let status = try await process.wait(child)",
        "    failures += process.success(status) ? 0 : 1",
        "print(failures)",
    )
    elapsed = timed(tmp_path, source, "0\n")
    # The bounds are loose: they catch a cost that grows out of hand, not noise.
    assert elapsed < 2.0, f"200 children took {elapsed:.2f}s"
    print(f"200 children: {elapsed:.2f}s")


def test_run_captures_16_mib(tmp_path: Path) -> None:
    source = program(
        "let ran = try await process.run('head', ['-c', '16777216', '/dev/zero'])",
        "print(ran.stdout.len())",
    )
    elapsed = timed(tmp_path, source, "16777216\n")
    assert elapsed < 1.0, f"16 MiB capture took {elapsed:.2f}s"
    print(f"16 MiB capture: {elapsed:.2f}s")


def test_cancelling_runs_kills_their_children_at_once(tmp_path: Path) -> None:
    source = program(
        "let tasks: list[Task[Result[ProcessResult, ProcessError]]] = []",
        "for i in 0..50:",
        "    tasks.append(spawn(process.run('sleep', ['30'])))",
        "await time.sleep(time.milliseconds(100))",
        "for task in tasks:",
        "    cancel(task)",
        "print(tasks.len())",
    )
    # Killing is about waiting, not about work. The children would sleep for 30 s.
    elapsed = timed(tmp_path, source, "50\n", clock=time.monotonic)
    assert elapsed < 10.0, f"cancelling 50 runs took {elapsed:.2f}s"
    print(f"cancel 50 runs: {elapsed:.2f}s")


def test_two_processes_add_to_one_counter(tmp_path: Path, name: str) -> None:
    folder = tmp_path / "adder"
    folder.mkdir()
    adder = folder / "adder.sl"
    adder.write_text(
        shared_program(
            f"let counter = try shared.open('{name}')",
            "for i in 0..1000000:",
            "    let before = shared.atomic_add_i64(counter, 0, 1)",
        )
    )
    compilation = compile_program(adder, folder / "build")
    assert compilation.returncode == 0, compilation.stderr
    source = shared_program(
        f"let counter = try shared.create('{name}', 8)",
        f"let first = spawn(process.run('{folder / 'build/adder'}'))",
        f"let second = spawn(process.run('{folder / 'build/adder'}'))",
        "for ended in [await first, await second]:",
        "    print(match ended:",
        "        Ok(ran) => process.success(ran.status)",
        "        _ => false)",
        "print(shared.atomic_load_i64(counter, 0))",
        prelude="import std.system.process as process\n\n",
        is_async=True,
    )
    elapsed = timed(tmp_path, source, "true\ntrue\n2000000\n")
    assert elapsed < 3.0, f"2 processes with 1000000 atomics each took {elapsed:.2f}s"
    print(f"atomics across processes: {elapsed:.2f}s")


def test_views_are_cheap_calls(tmp_path: Path) -> None:
    source = shared_program(
        "let buffer = try shared.allocate(8)",
        "let sum: int64 = 0",
        "for i in 0..10000000:",
        "    shared.set_i64(buffer, 0, i)",
        "    sum += shared.get_i64(buffer, 0)",
        "print(sum)",
    )
    elapsed = cheapest(lambda: timed(tmp_path, source, "49999995000000\n"), 1.0)
    assert elapsed < 1.0, f"10000000 writes and reads took {elapsed:.2f}s"
    print(f"view throughput: {elapsed:.2f}s")
