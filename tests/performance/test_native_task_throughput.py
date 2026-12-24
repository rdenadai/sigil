"""Measure Task creation, scheduling, and joining separately from the cost of compiling.

Coverage program: docs/examples/04-expert/21a-async-tasks.sl.
"""

import subprocess
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program
from tests.performance.processor_time import cpu_seconds

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]


def test_spawning_and_awaiting_many_tasks(tmp_path: Path) -> None:
    source = tmp_path / "fanout.sl"
    build_dir = tmp_path / "build"
    source.write_text(
        """async fn square(value: int32) -> int64:
    return value * value

async fn main() -> None:
    let total: int64 = 0
    for i in 0..100000:
        let t = spawn(square(i % 1000))
        total += await t
    print(total)
"""
    )
    compilation = compile_program(source, build_dir)
    assert compilation.returncode == 0, compilation.stderr

    started = cpu_seconds()
    result = subprocess.run([str(build_dir / "fanout")], capture_output=True, text=True, check=False, timeout=30)
    elapsed = cpu_seconds() - started

    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{100 * sum(i * i for i in range(1000))}\n"
    # Each Task owns a fiber stack; the bound only catches a per-Task cost that grows out of hand.
    assert elapsed < 5.0, f"100k spawn+await took {elapsed:.2f}s"


def test_many_tasks_sleep_at_once(tmp_path: Path) -> None:
    # docs/examples/04-expert/21-async-await.sl: timer waits overlap.
    source = tmp_path / "sleepers.sl"
    build_dir = tmp_path / "build"
    source.write_text(
        """from std.io import IoError, sleep

async fn nap(value: int32) -> Result[int32, IoError]:
    try await sleep(100 + value % 100)
    return Ok(value)

async fn main() -> Result[None, IoError]:
    let naps: list[Task[Result[int32, IoError]]] = []
    for i in 0..10000:
        naps.append(spawn(nap(i)))
    let total = 0
    for nap in naps:
        total += try await nap
    print(total)
    return Ok(None)
"""
    )
    compilation = compile_program(source, build_dir)
    assert compilation.returncode == 0, compilation.stderr

    started = time.perf_counter()
    result = subprocess.run([str(build_dir / "sleepers")], capture_output=True, text=True, check=False, timeout=30)
    elapsed = time.perf_counter() - started

    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{sum(range(10000))}\n"
    # One after the other the sleeps would take 25 minutes; the bound only catches waits that stop overlapping.
    assert elapsed < 20.0, f"10k overlapping sleeps took {elapsed:.2f}s"
