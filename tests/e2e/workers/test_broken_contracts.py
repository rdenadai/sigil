"""A clause that is false in a worker ends the worker, as a failed `assert` does.

docs/examples/04-expert/21i-worker-pools.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, asan_binary, require_asan
from tests.e2e.workers.programs import build, run, run_with_tsan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

DECLARATIONS = """type Small = int32 where value < 10

record Account:
    balance: int32
    invariant balance >= 0, 'an account has no debt'

fn half(x: int32) -> int32:
    requires x > 0
    return x // 2

fn requires_from_a_worker(x: int32) -> int32:
    requires x > 0
    return x

fn requires_from_a_call(x: int32) -> int32:
    return half(x)

fn ensures(x: int32) -> int32:
    ensures result > 0
    return x

fn record_invariant(x: int32) -> int32:
    return Account { balance: x }.balance

fn refinement(x: int32) -> int32:
    return int32(Small(5 - x))

fn inside_a_clause(x: int32) -> int32:
    requires 10 // (x + 5) > 0
    return x
"""

# The first line of the message, and what follows it.
BROKEN = {
    "requires_from_a_worker": ("requires x > 0", "  --> program.sl:15:5\n  blame: caller"),
    "requires_from_a_call": (
        "requires x > 0",
        "  --> program.sl:11:5\n  caller: program.sl:19:12\n  blame: caller",
    ),
    "ensures": ("ensures result > 0", "  --> program.sl:22:5\n  blame: function"),
    "record_invariant": (
        "invariant balance >= 0: an account has no debt",
        "  --> program.sl:8:5\n  literal: program.sl:26:12\n  blame: record literal",
    ),
    "refinement": (
        "Small requires value < 10",
        "  --> program.sl:4:20\n  value: program.sl:29:18\n  blame: conversion",
    ),
}


def test_a_false_clause_ends_only_the_worker(tmp_path: Path) -> None:
    joins = "".join(f"    print(await worker.join(try worker.spawn({entry}, -5)))\n" for entry in BROKEN)
    source = f"""{DECLARATIONS}
async fn main() -> Result[None, WorkerError]:
{joins}    print(try await worker.join(try worker.spawn(half, 8)))
    return Ok(None)
"""
    messages = [f"contract violated: {clause}\n{rest}" for clause, rest in BROKEN.values()]
    stdout = "".join(f"Err(WorkerError {{ reason: Trapped, message: {message} }})\n" for message in messages) + "4\n"
    stderr = "".join(f"worker trapped: {message}\n" for message in messages)
    result = run(build(tmp_path, source))
    assert (result.returncode, result.stdout, result.stderr) == (0, stdout, stderr)
    run_with_tsan(tmp_path, stdout, stderr=stderr)


def test_a_trap_inside_a_clause_names_the_clause(tmp_path: Path) -> None:
    source = f"""{DECLARATIONS}
async fn main() -> Result[None, WorkerError]:
    print(await worker.join(try worker.spawn(inside_a_clause, -5)))
    return Ok(None)
"""
    result = run(build(tmp_path, source))
    assert (result.returncode, result.stdout) == (
        0,
        "Err(WorkerError { reason: Trapped, message: invalid operation })\n",
    )
    clause = "requires 10 // (x + 5) > 0\n  --> program.sl:32:5"
    assert result.stderr == f"worker trapped: invalid operation\ninside contract: {clause}\n"


def test_a_false_clause_in_the_main_thread_ends_the_process(tmp_path: Path) -> None:
    source = f"""{DECLARATIONS}
fn endless(value: int32) -> int32:
    loop true:
        value += 0
    return value

async fn main() -> Result[None, WorkerError]:
    let waiting = try worker.spawn(endless, 5)
    match await worker.join(try worker.spawn(requires_from_a_call, -5)):
        Ok(value) => print(value)
        Err(error) => print(error.reason)
    print(requires_from_a_call(-5))
    let _ = await worker.join(waiting)
    return Ok(None)
"""
    result = run(build(tmp_path, source))
    clause, rest = BROKEN["requires_from_a_call"]
    message = f"contract violated: {clause}\n{rest}\n"
    assert (result.returncode, result.stdout, result.stderr) == (-6, "Trapped\n", f"worker trapped: {message}{message}")


def test_a_pool_replaces_a_worker_that_broke_a_contract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = """from std.concurrent.worker import Receiver

fn half(x: int32) -> int32:
    requires x > 0
    return x // 2

async fn work(jobs: Receiver[int32]) -> Result[None, WorkerError]:
    loop:
        let job = try await worker.recv(jobs)
        if job is int32:
            print(half(job))
        else:
            return Ok(None)

async fn main() -> Result[None, WorkerError]:
    let (jobs, inbox) = try worker.channel[int32](8)
    for job in [2, -1, 6, -1, 10]:
        try await worker.send(jobs, job)
    worker.close(jobs)
    for _ in 0..3:
        match await worker.join(try worker.spawn(work, inbox)):
            Ok(_) => print(true)
            Err(_) => print(false)
    return Ok(None)
"""
    expected = "1\nfalse\n3\nfalse\n5\ntrue\n"
    result = run(build(tmp_path, source))
    assert (result.returncode, result.stdout) == (0, expected)
    assert result.stderr.count("worker trapped: contract violated: requires x > 0\n") == 2
    run_with_tsan(tmp_path, expected, stderr=result.stderr)
    require_asan()
    # A trap leaks the objects of its worker by design, so only invalid memory accesses are looked for.
    monkeypatch.setenv("ASAN_OPTIONS", "detect_leaks=0")
    checked = run(asan_binary(tmp_path, tmp_path / "build/program.ll"))
    assert (checked.returncode, checked.stdout, checked.stderr) == (0, expected, result.stderr)
