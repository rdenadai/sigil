"""Several workers that receive from one channel.

docs/examples/04-expert/21i-worker-pools.sl
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.workers.programs import build, run, run_everywhere, run_with_tsan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

IMPORTS = """import std.time as time
from std.worker import Receiver, Sender

"""
CLOSED = "Err(WorkerError { reason: Closed, message: send: the channel is closed })"
TRAPPED = "worker trapped: Runtime error: list.get: index 5 out of range for length 1\n"


def test_each_message_goes_to_one_receiver_in_order(tmp_path: Path) -> None:
    source = f"""{IMPORTS}record Part:
    count: int64
    sum: int64
    in_order: bool

async fn work(jobs: Receiver[tuple[int32, int64]]) -> Result[Part, WorkerError]:
    let last: list[int64] = [-1, -1, -1]
    let count: int64 = 0
    let sum: int64 = 0
    let in_order = true
    loop:
        let next = try await worker.recv(jobs)
        if next is None:
            return Ok(Part {{ count: count, sum: sum, in_order: in_order }})
        let (who, value) = next ?? (0, 0)
        in_order := in_order and value > last.get(who)
        last.set(who, value)
        count += 1
        sum += value

async fn produce(job: tuple[Sender[tuple[int32, int64]], int32]) -> Result[None, WorkerError]:
    let (out, who) = job
    for number in 0..5000:
        try await worker.send(out, (who, int64(number)))
    return Ok(None)

fn start() -> Result[list[Worker[Result[Part, WorkerError]]], WorkerError]:
    let (jobs, inbox) = try worker.channel[tuple[int32, int64]](8)
    let started: list[Worker[Result[Part, WorkerError]]] = []
    for _ in 0..8:
        started.append(try worker.spawn(work, inbox))
    for who in 0..3:
        let _ = try worker.spawn(produce, (jobs, who))
    return Ok(started)

async fn main() -> Result[None, WorkerError]:
    let count: int64 = 0
    let sum: int64 = 0
    let in_order = true
    for one in try start():
        let part = try try await worker.join(one)
        count += part.count
        sum += part.sum
        in_order := in_order and part.in_order
    print((count, sum, in_order))
    return Ok(None)
"""
    run_everywhere(tmp_path, source, "(15000, 37492500, true)\n")


def test_receivers_that_give_up_lose_no_message(tmp_path: Path) -> None:
    source = f"""{IMPORTS}async fn work(job: tuple[Receiver[int64], Sender[int64]]) -> Result[None, WorkerError]:
    let (jobs, done) = job
    loop:
        let first = spawn(worker.recv(jobs))
        let second = spawn(worker.recv(jobs))
        await time.sleep(time.microseconds(200))
        cancel(second)
        cancel(first)
        let value = match await time.timeout(worker.recv(jobs), time.milliseconds(1)):
            Ok(got) => try got
            Err(_) => int64(-1)
        if value is None:
            return Ok(None)
        if (value ?? 0) >= 0:
            try await worker.send(done, value ?? 0)

fn start() -> Result[tuple[Sender[int64], Receiver[int64]], WorkerError]:
    let (jobs, inbox) = try worker.channel[int64](4)
    let (done, results) = try worker.channel[int64](4)
    for _ in 0..6:
        let _ = try worker.spawn(work, (inbox, done))
    return Ok((jobs, results))

async fn feed(jobs: Sender[int64]) -> Result[None, WorkerError]:
    for number in 0..1000:
        try await worker.send(jobs, int64(number))
        if number % 50 == 0:
            await time.sleep(time.milliseconds(2))
    return Ok(None)

async fn main() -> Result[None, WorkerError]:
    let (jobs, results) = try start()
    let feeding = spawn(feed(jobs))
    let seen: set[int64] = {{}}
    for _ in 0..1000:
        seen.add((try await worker.recv(results)) ?? -1)
    print(len(seen))
    try await feeding
    worker.close(jobs)
    print(try await worker.recv(results))
    return Ok(None)
"""
    run_everywhere(tmp_path, source, "1000\nNone\n")


def test_a_message_that_arrived_for_nobody_is_the_next_one(tmp_path: Path) -> None:
    source = f"""{IMPORTS}async fn main() -> Result[None, WorkerError]:
    let (tx, rx) = try worker.channel[tuple[list[string], Sender[string]]](4)
    let (other, answers) = try worker.channel[string](4)
    # Both have a message and nobody has awaited them.
    let waiting = [spawn(worker.recv(rx)), spawn(worker.recv(rx))]
    try await worker.send(tx, (['a', 'b'], other))
    try await worker.send(tx, (['c'], other))
    await time.sleep(time.milliseconds(1))
    waiting.clear()
    let next = try await worker.recv(rx)
    if next is tuple[list[string], Sender[string]]:
        let (words, answer) = next
        print(words)
        try await worker.send(answer, 'still open')
    print(await worker.recv(answers))
    worker.close(tx)
    let last = try await worker.recv(rx)
    print(last is None)
    print((try await worker.recv(rx)) is None)
    return Ok(None)
"""
    run_everywhere(tmp_path, source, "[a, b]\nOk(still open)\nfalse\ntrue\n")


def test_the_last_receiver_closes_the_channel(tmp_path: Path) -> None:
    source = f"""{IMPORTS}async fn work(job: tuple[Receiver[int32], Sender[string]]) -> Result[None, WorkerError]:
    let (jobs, done) = job
    let next = try await worker.recv(jobs)
    try await worker.send(done, 'one job')
    if (next ?? 0) == 5:
        print([1].get(5))
    return Ok(None)

async fn start(done: Sender[string]) -> Result[Sender[int32], WorkerError]:
    let (jobs, inbox) = try worker.channel[int32](1)
    for _ in 0..3:
        let _ = try worker.spawn(work, (inbox, done))
    return Ok(jobs)

async fn main() -> Result[None, WorkerError]:
    let (done, finished) = try worker.channel[string](1)
    let jobs = try await start(done)
    for job in [1, 5, 1]:
        try await worker.send(jobs, job)
        print(try await worker.recv(finished))
    # The queue takes one more until the last worker has ended, and the send after it cannot wait for ever.
    let _ = await worker.send(jobs, 1)
    print(await worker.send(jobs, 1))

    # Close with receivers that wait, here and in other workers.
    let (more, inbox) = try worker.channel[int32](1)
    let started = [try worker.spawn(work, (inbox, done)), try worker.spawn(work, (inbox, done))]
    let here = spawn(worker.recv(inbox))
    await time.sleep(time.milliseconds(20))
    worker.close(more)
    print(await here)
    print((try await worker.recv(finished), try await worker.recv(finished)))
    for one in started:
        print(await worker.join(one))
    return Ok(None)
"""
    expected = "one job\n" * 3 + f"{CLOSED}\nOk(None)\n(one job, one job)\n" + "Ok(Ok(None))\n" * 2
    result = run(build(tmp_path, source))
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, TRAPPED)
    run_with_tsan(tmp_path, expected, stderr=TRAPPED)


@pytest.mark.parametrize(
    "pause",
    [
        pytest.param("continue", id="messages-on-their-way"),
        pytest.param("await time.sleep(time.milliseconds(5))", id="messages-that-nobody-awaited"),
    ],
)
def test_messages_that_a_trapped_worker_did_not_see_go_to_another(tmp_path: Path, pause: str) -> None:
    source = f"""{IMPORTS}async fn broken(job: tuple[Receiver[string], Sender[string]]) -> None:
    let (jobs, ready) = job
    let first = spawn(worker.recv(jobs))
    let second = spawn(worker.recv(jobs))
    let _ = await worker.send(ready, 'both wait')
    let start = time.monotonic()
    loop start.elapsed() < time.milliseconds(300):
        {pause}
    print([1].get(5))

async fn main() -> Result[None, WorkerError]:
    let (tx, rx) = try worker.channel[string](1)
    let (ready, told) = try worker.channel[string](1)
    let failed = try worker.spawn(broken, (rx, ready))
    print(try await worker.recv(told))
    for text in ['first', 'second', 'third']:
        try await worker.send(tx, text)
    let _ = await worker.join(failed)
    for _ in 0..3:
        print(try await worker.recv(rx))
    return Ok(None)
"""
    expected = "both wait\nfirst\nsecond\nthird\n"
    result = run(build(tmp_path, source))
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, TRAPPED)
    run_with_tsan(tmp_path, expected, stderr=TRAPPED)
