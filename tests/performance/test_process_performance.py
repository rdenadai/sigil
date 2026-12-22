"""Measure `std.process` separately from the cost of compiling.

Coverage program: docs/examples/04-expert/21d-child-processes.sl.
"""

import subprocess
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program
from tests.e2e.process.programs import program

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]


def timed(tmp_path: Path, source: str, expected: str) -> float:
    path = tmp_path / "program.sl"
    path.write_text(source)
    compilation = compile_program(path, tmp_path / "build")
    assert compilation.returncode == 0, compilation.stderr
    started = time.perf_counter()
    result = subprocess.run([str(tmp_path / "build/program")], capture_output=True, text=True, check=False, timeout=30)
    elapsed = time.perf_counter() - started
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
        "let slept = await io.sleep(100)",
        "for task in tasks:",
        "    cancel(task)",
        "print(tasks.len())",
    )
    elapsed = timed(tmp_path, source, "50\n")
    assert elapsed < 2.0, f"cancelling 50 runs took {elapsed:.2f}s"
    print(f"cancel 50 runs: {elapsed:.2f}s")
