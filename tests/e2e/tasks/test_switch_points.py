"""Where a Task lets others run: only at an `await` that has to wait, and at the end of a `handle` that spawns.

Coverage program: docs/examples/04-expert/21a-async-tasks.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# `other` is ready before each step, so its name comes first only when the step lets it run.
PRELUDE = """import std.chrono.time as time
import std.concurrent.worker as worker
from std.concurrent.worker import WorkerError

let order: list[string] = []

effect Ask:
    fn ask() -> int32:
        ...

fn need() -> int32 & {Ask}:
    return perform Ask.ask()

async fn nothing() -> int32:
    return 1

async fn note(name: string) -> None:
    order.append(name)

fn show(step: string) -> None:
    order.append('main')
    print(`{step}: {order}`)

async fn end(other: Task[None]) -> None:
    await other
    order.clear()

fn numbers() -> Iterator[int32]:
    yield 1
    yield 2

fn total() -> Result[int32, PipelineError]:
    let sum = 0
    for number in numbers():
        sum += number
    return Ok(sum)

"""


def test_a_task_lets_others_run_only_at_known_places(tmp_path: Path) -> None:
    source = (
        PRELUDE
        + """async fn main() -> Result[None, WorkerError]:
    let done = spawn(nothing())
    await done
    let (out, inbox) = try worker.channel[int32](4)

    let a = spawn(note('other'))
    await done
    show('await of a Task that has ended')
    await end(a)

    let b = spawn(note('other'))
    let sent = spawn(worker.send(out, 1))
    let asleep = spawn(time.sleep(time.milliseconds(0)))
    cancel(asleep)
    let _ = total()
    print('text')
    show('spawn, cancel, print, a generator')
    await end(b)

    let c = spawn(note('other'))
    let answer: int32 = handle need():
        effect Ask.ask():
            return resume 2
    show(`a handle that spawns nothing {answer}`)
    await end(c)

    let d = spawn(note('other'))
    await nothing()
    show('await of a new Task')
    await end(d)

    let e = spawn(note('other'))
    try await worker.send(out, 2)
    show('await of a send that has room')
    await end(e)

    let f = spawn(note('other'))
    let first = try await worker.recv(inbox)
    show(`await of a recv that has a message {first}`)
    await end(f)

    let _ = handle need():
        effect Ask.ask():
            let _ = spawn(note('other'))
            order.append('clause')
            return resume 2
    show('the end of a handle that spawns')
    return Ok(None)
"""
    )
    expected = """await of a Task that has ended: [main]
text
spawn, cancel, print, a generator: [main]
a handle that spawns nothing 2: [main]
await of a new Task: [other, main]
await of a send that has room: [other, main]
await of a recv that has a message 1: [other, main]
the end of a handle that spawns: [clause, other, main]
"""
    run_with_asan(tmp_path, source, expected)


def test_a_change_without_an_await_is_whole(tmp_path: Path) -> None:
    """A value that is read, awaited, and written back loses the changes of the others: a race in the logic."""
    source = (
        PRELUDE
        + """let safe = 0
let lost = 0

async fn add() -> None:
    for _ in 0..100:
        let before = safe
        let _ = total()
        safe := before + 1
        let old = lost
        await nothing()
        lost := old + 1

async fn main() -> None:
    let started = [spawn(add()), spawn(add()), spawn(add())]
    for one in started:
        await one
    print((safe, lost))
"""
    )
    run_with_asan(tmp_path, source, "(300, 100)\n")


def test_a_cancelled_task_stops_at_an_await_that_would_not_wait(tmp_path: Path) -> None:
    source = (
        PRELUDE
        + """let own: list[Task[None]] = []

async fn work(done: Task[int32]) -> None:
    try:
        cancel(own.get(0))
        print('still runs')
        await done
        print('never')
    finally:
        print('cleanup')

async fn main() -> None:
    let done = spawn(nothing())
    await done
    own.append(spawn(work(done)))
    await time.sleep(time.milliseconds(1))
    own.clear()
    print('end')
"""
    )
    run_with_asan(tmp_path, source, "still runs\ncleanup\nend\n")
