"""Bound the cost of workers and channels, without the cost of compiling.

Coverage program: docs/examples/04-expert/21f-workers.sl.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program
from tests.performance.processor_time import cpu_seconds

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]

HEADER = """import std.concurrent.worker as worker
import std.system.shared as shared
from std.system.shared import SharedBuffer
from std.concurrent.worker import Receiver, Sender, Worker, WorkerError

"""


def seconds(tmp_path: Path, name: str, source: str, expected: str, *, runs: int = 1) -> float:
    """Compile a program and return the processor time of all its threads in the cheapest run."""
    program = tmp_path / f"{name}.sl"
    program.write_text(HEADER + source)
    compilation = compile_program(program, tmp_path / "build")
    assert compilation.returncode == 0, compilation.stderr
    times = []
    for _ in range(runs):
        started = cpu_seconds()
        result = subprocess.run(
            [str(tmp_path / "build" / name)], capture_output=True, text=True, check=False, timeout=30
        )
        times.append(cpu_seconds() - started)
        assert (result.returncode, result.stdout) == (0, expected), result.stderr
    return min(times)


def test_spawning_and_joining_workers(tmp_path: Path) -> None:
    source = """fn same(value: int64) -> int64:
    return value

async fn main() -> Result[None, WorkerError]:
    let total: int64 = 0
    for i in 0..200:
        total += try await worker.join(try worker.spawn(same, int64(i)))
    print(total)
    return Ok(None)
"""
    assert seconds(tmp_path, "spawns", source, "19900\n") < 1.0


def test_round_trips_between_two_workers(tmp_path: Path) -> None:
    source = """async fn echo(ends: tuple[Receiver[int64], Sender[int64]]) -> Result[None, WorkerError]:
    let (questions, answers) = ends
    loop:
        let next = try await worker.recv(questions)
        if next is None:
            break
        try await worker.send(answers, next ?? 0)
    return Ok(None)

async fn main() -> Result[None, WorkerError]:
    let (ask, questions) = try worker.channel[int64](1)
    let (answer, answers) = try worker.channel[int64](1)
    let _ = try worker.spawn(echo, (questions, answer))
    let total: int64 = 0
    for i in 0..10000:
        try await worker.send(ask, int64(i))
        let back = try await worker.recv(answers)
        total += back ?? 0
    worker.close(ask)
    print(total)
    return Ok(None)
"""
    assert seconds(tmp_path, "trips", source, "49995000\n") < 1.0


def test_many_small_messages(tmp_path: Path) -> None:
    source = """async fn produce(out: Sender[int64]) -> Result[None, WorkerError]:
    for i in 0..300000:
        try await worker.send(out, int64(i))
    worker.close(out)
    return Ok(None)

async fn main() -> Result[None, WorkerError]:
    let (tx, rx) = try worker.channel[int64](1024)
    let _ = try worker.spawn(produce, tx)
    let total: int64 = 0
    loop:
        let next = try await worker.recv(rx)
        if next is None:
            break
        total += next ?? 0
    print(total)
    return Ok(None)
"""
    assert seconds(tmp_path, "messages", source, "44999850000\n") < 4.0


def test_a_large_result_arrives_without_a_copy(tmp_path: Path) -> None:
    source = """fn build(count: int32) -> list[int64]:
    let values: list[int64] = []
    for i in 0..count:
        values.append(int64(i))
    return values

"""
    here = """fn main():
    print(len(build(8388608)))
"""
    there = """async fn main() -> Result[None, WorkerError]:
    print(len(try await worker.join(try worker.spawn(build, 8388608))))
    return Ok(None)
"""
    alone = seconds(tmp_path, "here", source + here, "8388608\n", runs=3)
    assert seconds(tmp_path, "there", source + there, "8388608\n", runs=3) < 1.5 * alone + 0.3


def test_atomic_additions_of_four_workers(tmp_path: Path) -> None:
    source = """fn add(buffer: SharedBuffer) -> None:
    for _ in 0..1000000:
        shared.atomic_add_i64(buffer, 0, 1)

async fn count(buffer: SharedBuffer) -> Result[int64, WorkerError]:
    let started: list[Worker[None]] = []
    for _ in 0..4:
        started.append(try worker.spawn(add, buffer))
    for one in started:
        try await worker.join(one)
    return Ok(shared.atomic_load_i64(buffer, 0))

async fn main() -> Result[None, WorkerError]:
    match shared.allocate(8):
        Ok(buffer) => print(try await count(buffer))
        Err(error) => print(error.reason)
    return Ok(None)
"""
    assert seconds(tmp_path, "atomics", source, "4000000\n") < 2.0


@pytest.mark.skipif(len(os.sched_getaffinity(0)) < 4, reason="needs four processors")
def test_four_workers_run_at_the_same_time(tmp_path: Path) -> None:
    """Four workers take about as long as four processes that do the same work at the same time.

    Other jobs on the machine slow both down alike. Workers that wait for each other would take four times as long.
    """
    source = """fn spin(steps: int64) -> int64:
    let state: int64 = 1
    let left = steps
    loop left > 0:
        state := (state * 48271) % 2147483647
        left -= 1
    return state % 1

async fn main() -> Result[None, WorkerError]:
    let started: list[Worker[int64]] = []
    for _ in 0..WORKERS:
        started.append(try worker.spawn(spin, STEPS))
    let total: int64 = 0
    for one in started:
        total += try await worker.join(one)
    print(total)
    return Ok(None)
"""

    def run(workers: int, processes: int) -> float:
        binary = str(tmp_path / "build" / f"spin{workers}")
        started = time.perf_counter()
        running = [subprocess.Popen([binary], stdout=subprocess.PIPE, text=True) for _ in range(processes)]
        assert [process.communicate(timeout=60)[0] for process in running] == ["0\n"] * processes
        return time.perf_counter() - started

    for workers in (1, 4):
        text = source.replace("WORKERS", str(workers)).replace("STEPS", "40000000")
        seconds(tmp_path, f"spin{workers}", text, "0\n")
    times = [(run(4, 1), run(1, 4)) for _ in range(3)]
    assert min(four for four, _ in times) < 2 * min(alone for _, alone in times), times
