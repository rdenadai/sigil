"""SEP-122: a failed test cancels its Tasks and runs them to their end, so that their cleanups run (#843)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, NATIVE_ONLY, compile_program, require_asan


# Coverage: docs/examples/04-expert/21q-async-injection.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP, NATIVE_ONLY]

PROGRAM = """from std.chrono.time import sleep, Duration

async fn pause(milliseconds: int64) -> None:
    let _ = await sleep(Duration(milliseconds * 1000000))

# The cleanup reads a value that the Task owns: a late release would show.
async fn holds(name: string) -> None:
    let kept = [`cleanup {name}`]
    try:
        await pause(60000)
    finally:
        print(kept.get(0))

async fn fails() -> None:
    await pause(1)
    assert 1 == 2, 'in the awaited Task'

async fn angry() -> None:
    try:
        await pause(60000)
    finally:
        assert false, 'in a cleanup'

async fn ticket() -> Resource[int32]:
    await pause(1)
    yield 1
    await pause(1)
    print('ticket returned')

@inject(ticket)
async fn with_ticket(ticket: int32) -> None:
    await pause(60000)

fn numbers() -> Iterator[int32]:
    yield 1
    assert false, 'in a generator'

fn consume() -> Result[None, Error]:
    for item in numbers():
        print(item)
    return Ok(None)

test 'the body fails':
    let _ = spawn(holds('beside the body'))
    let _ = spawn(with_ticket())
    await pause(5)
    assert false, 'in the body'

test 'an awaited Task fails':
    let _ = spawn(holds('beside the awaited Task'))
    await fails()
    print('not reached')

test 'a second failure':
    let _ = spawn(angry())
    let _ = spawn(holds('after the angry one'))
    await pause(5)
    assert false, 'first'

test 'a generator fails':
    let _ = spawn(holds('beside the generator'))
    await pause(5)
    let _ = consume()

@inject(ticket)
test 'an injected test fails'(ticket: int32):
    let _ = spawn(holds('of the injected test'))
    await pause(5)
    assert false, 'injected'
"""

EXPECTED = {
    "the body fails": {"cleanup beside the body", "ticket returned"},
    "an awaited Task fails": {"cleanup beside the awaited Task"},
    "a second failure": {"cleanup after the angry one"},
    "a generator fails": {"1", "cleanup beside the generator"},
    "an injected test fails": {"cleanup of the injected test", "ticket returned"},
}


@pytest.mark.parametrize("options", [(), ("--sanitize=address",)], ids=["plain", "asan"])
def test_the_tasks_of_a_failed_test_run_their_cleanups(tmp_path: Path, options: tuple[str, ...]) -> None:
    if options:
        require_asan()
    program = tmp_path / "drain_test.sl"
    program.write_text(PROGRAM)
    result = compile_program(program, tmp_path / "build", "--test", *options, "--format=json")
    assert result.returncode == 1, result.stderr
    assert "Sanitizer" not in result.stdout + result.stderr
    results = {case["name"]: case for case in json.loads(result.stdout)["results"]}
    for name, lines in EXPECTED.items():
        assert results[name]["status"] == "fail", results[name]
        assert set(results[name]["stdout"].splitlines()) == lines, results[name]
    assert "assertion failed: assert false, 'in a cleanup'" in results["a second failure"]["stderr"]


OWN_FINALLY = """from std.chrono.time import sleep, Duration

async fn pause(milliseconds: int64) -> None:
    let _ = await sleep(Duration(milliseconds * 1000000))

fn check(value: int64) -> None:
    try:
        assert value == 0, 'in a helper'
    finally:
        print('helper')

async fn fails() -> None:
    try:
        await pause(1)
        assert false, 'in the awaited Task'
    finally:
        print('failed Task')

async fn waits() -> None:
    let kept = ['waiting Task']
    try:
        await fails()
    finally:
        print(kept.get(0))

async fn ticket() -> Resource[int32]:
    yield 1
    print('ticket returned')

@inject(ticket)
async fn with_ticket(ticket: int32) -> None:
    try:
        assert false, 'with a ticket'
    finally:
        print('ticket in use')

fn refused() -> Result[None, string]:
    return Err('no')

fn recovers() -> Result[None, string]:
    try:
        try refused()
    catch _:
        assert false, 'in the catch'
    finally:
        print('after the catch')
    return Ok(None)

fn left() -> int64:
    try:
        return 1
    finally:
        print('left')

test 'a synchronous test fails':
    let seen = ['outer']
    try:
        for index in 0..2:
            try:
                assert left() == 1
                check(index)
            finally:
                print(`inner {index}`)
    finally:
        seen.append('changed')
        print(','.join(seen))

test 'an async body fails':
    try:
        await pause(1)
        assert false, 'in the body'
    finally:
        print('body')

test 'the waiting Tasks end too':
    try:
        await waits()
    finally:
        print('test body')

test 'an inner resource is released first':
    try:
        await with_ticket()
    finally:
        print('test body')

test 'a second failure in a finally':
    try:
        try:
            assert false, 'first'
        finally:
            assert false, 'second'
    finally:
        print('outer still runs')

test 'a failure in a catch':
    let _ = recovers()
"""

OWN_LINES = {
    "a synchronous test fails": ["left", "helper", "inner 0", "left", "helper", "inner 1", "outer,changed"],
    "an async body fails": ["body"],
    "the waiting Tasks end too": ["failed Task", "waiting Task", "test body"],
    "an inner resource is released first": ["ticket in use", "ticket returned", "test body"],
    "a second failure in a finally": ["outer still runs"],
    "a failure in a catch": ["after the catch"],
}


@pytest.mark.parametrize("options", [(), ("--optimize",), ("--sanitize=address",)], ids=["plain", "optimized", "asan"])
def test_the_failing_task_runs_its_own_finally_blocks(tmp_path: Path, options: tuple[str, ...]) -> None:
    """#857: the Task that failed, and the ones that wait for it, run their `finally` blocks, innermost first."""
    if "--sanitize=address" in options:
        require_asan()
    program = tmp_path / "finally_test.sl"
    program.write_text(OWN_FINALLY)
    result = compile_program(program, tmp_path / "build", "--test", *options, "--format=json")
    assert result.returncode == 1, result.stderr
    assert "Sanitizer" not in result.stdout + result.stderr
    results = {case["name"]: case for case in json.loads(result.stdout)["results"]}
    for name, lines in OWN_LINES.items():
        assert results[name]["status"] == "fail", results[name]
        assert results[name]["stdout"].splitlines() == lines, results[name]
    assert "assert false, 'second'" in results["a second failure in a finally"]["stderr"]
