"""Channels of std.concurrent.worker: order, full channels, closing, handles that are sent, cancellation and traps.

docs/examples/04-expert/21f-workers.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.workers.programs import build, run, run_everywhere, run_with_tsan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

IMPORTS = """import std.files.io as io
import std.chrono.time as time
from std.concurrent.worker import Receiver, Sender

async fn take[T](rx: Receiver[T]) -> Option[T]:
    return match await worker.recv(rx):
        Ok(value) => value
        Err(_) => None

"""


CLOSED = "Err(WorkerError { reason: Closed, message: send: the channel is closed })"


def test_messages_arrive_in_order_through_a_full_channel(tmp_path: Path) -> None:
    source = """async fn produce(out: Sender[string]) -> Result[int32, WorkerError]:
    for i in 0..200:
        try await worker.send(out, `message {i}`)
    return Ok(200)

async fn main() -> Result[None, WorkerError]:
    let (tx, rx) = try worker.channel[string](1)
    let producer = try worker.spawn(produce, tx)
    let got: list[string] = []
    for _ in 0..200:
        let next = await take(rx)
        got.append(next ?? 'closed')
    print(all_in_order(got))
    print(try await worker.join(producer))
    worker.close(tx)
    print(try await worker.recv(rx))
    print(try await worker.recv(rx))
    return Ok(None)

fn all_in_order(got: list[string]) -> bool:
    for i, message in got:
        if message != `message {i}`:
            return false
    return true
"""
    run_everywhere(tmp_path, IMPORTS + source, "true\n200\nNone\nNone\n")


def test_closing_from_each_side(tmp_path: Path) -> None:
    source = """async fn main() -> Result[None, WorkerError]:
    let (tx, rx) = try worker.channel[string](4)
    try await worker.send(tx, 'one')
    try await worker.send(tx, 'two')
    let same = tx
    worker.close(same)
    worker.close(tx)
    print(await worker.send(tx, 'three'))
    print(try await worker.recv(rx))
    print(try await worker.recv(rx))
    print(try await worker.recv(rx))
    print(try await without_receiver())
    print(try await without_sender())
    print(try await blocked_send_without_receiver())
    return Ok(None)

async fn without_receiver() -> Result[Result[None, WorkerError], WorkerError]:
    let (tx, _) = try worker.channel[list[string]](4)
    return Ok(await worker.send(tx, ['lost']))

async fn without_sender() -> Result[Option[int32], WorkerError]:
    let (_, rx) = try worker.channel[int32](4)
    return Ok(try await worker.recv(rx))

async fn blocked(tx: Sender[string]) -> Result[None, WorkerError]:
    try await worker.send(tx, 'kept')
    return await worker.send(tx, 'waits')

async fn blocked_send_without_receiver() -> Result[Result[None, WorkerError], WorkerError]:
    let (tx, started) = try with_a_worker()
    let sending = spawn(blocked(tx))
    try await worker.join(started)
    return Ok(await sending)

# The worker has the only Receiver.
fn with_a_worker() -> Result[tuple[Sender[string], Worker[None]], WorkerError]:
    let (tx, rx) = try worker.channel[string](1)
    return Ok((tx, try worker.spawn(drop_it, rx)))

fn drop_it(rx: Receiver[string]) -> None:
    return None
"""
    run_everywhere(tmp_path, IMPORTS + source, f"{CLOSED}\none\ntwo\nNone\n{CLOSED}\nNone\n{CLOSED}\n")


def test_many_senders_and_one_receiver(tmp_path: Path) -> None:
    source = """async fn produce(job: tuple[int32, Sender[tuple[int32, list[string]]]]) -> None:
    let (who, out) = job
    for i in 0..50:
        let _ = await worker.send(out, (who, [`{who}`, `{i}`]))

async fn main() -> Result[None, WorkerError]:
    let rx = try start()
    let counts: list[int32] = [0, 0, 0, 0, 0, 0]
    let in_order = true
    loop true:
        let next = try await worker.recv(rx)
        if next is None:
            break
        let (who, words) = next ?? (0, [])
        in_order := in_order and words.get(1) == `{counts.get(who)}`
        counts.set(who, counts.get(who) + 1)
    print((counts, in_order))
    return Ok(None)

fn start() -> Result[Receiver[tuple[int32, list[string]]], WorkerError]:
    let (tx, rx) = try worker.channel[tuple[int32, list[string]]](3)
    for who in 0..6:
        let _ = try worker.spawn(produce, (who, tx))
    return Ok(rx)
"""
    run_everywhere(tmp_path, IMPORTS + source, "([50, 50, 50, 50, 50, 50], true)\n")


def test_a_message_is_a_copy_from_the_time_of_the_call(tmp_path: Path) -> None:
    source = """async fn main() -> Result[None, WorkerError]:
    let (tx, rx) = try worker.channel[list[string]](4)
    let words = ['a']
    let sending = worker.send(tx, words)
    words.append('b')
    try await sending
    try await worker.send(tx, words)
    words.append('c')
    print((try await worker.recv(rx), try await worker.recv(rx), words))
    let (frozen, thawed) = try worker.channel[tuple[list[string], list[string]]](1)
    try await worker.send(frozen, (words, words))
    print(try await worker.recv(thawed))
    return Ok(None)
"""
    run_everywhere(tmp_path, IMPORTS + source, "([a], [a, b], [a, b, c])\n([a, b, c], [a, b, c])\n")


def test_a_receiver_that_was_sent_keeps_working(tmp_path: Path) -> None:
    source = """async fn consume(rx: Receiver[string]) -> int32:
    let count = 0
    loop true:
        let next = await take(rx)
        if next is None:
            break
        count += 1
    return count

async fn main() -> Result[None, WorkerError]:
    let (tx, rx) = try worker.channel[string](4)
    let waiting = spawn(worker.recv(rx))
    await time.sleep(time.milliseconds(1))
    let consumer = try worker.spawn(consume, rx)
    for i in 0..20:
        try await worker.send(tx, `{i}`)
    print(try await waiting)
    let count = 1
    worker.close(tx)
    count += await consume(rx)
    print(count + try await worker.join(consumer))
    return Ok(None)
"""
    run_everywhere(tmp_path, IMPORTS + source, "0\n20\n")


def test_channels_go_through_channels_and_results(tmp_path: Path) -> None:
    source = """async fn serve(requests: Receiver[tuple[int64, Sender[int64]]]) -> None:
    loop true:
        let next = await take(requests)
        if next is tuple[int64, Sender[int64]]:
            let (number, reply) = next
            let _ = await worker.send(reply, number * 2)
        else:
            break

async fn open(value: None) -> Result[Receiver[string], WorkerError]:
    let (tx, rx) = try worker.channel[string](4)
    try await worker.send(tx, 'from a result')
    return Ok(rx)

async fn main() -> Result[None, WorkerError]:
    let (tx, requests) = try worker.channel[tuple[int64, Sender[int64]]](4)
    let server = try worker.spawn(serve, requests)
    let (reply, answers) = try worker.channel[int64](1)
    for i in 1..=3:
        try await worker.send(tx, (int64(i), reply))
        print(try await worker.recv(answers))
    worker.close(tx)
    try await worker.join(server)
    let opened = try await worker.join(try worker.spawn(open, None))
    print(try await worker.recv(opened))
    print(try await worker.recv(opened))
    return Ok(None)
"""
    run_everywhere(tmp_path, IMPORTS + source, "2\n4\n6\nfrom a result\nNone\n")


def test_a_cancelled_wait_loses_no_message(tmp_path: Path) -> None:
    source = """async fn main() -> Result[None, WorkerError]:
    let (tx, rx) = try worker.channel[string](1)
    let gone = spawn(worker.recv(rx))
    await time.sleep(time.milliseconds(1))
    let handed = spawn(worker.send(tx, 'first'))
    cancel(gone)
    print(try await worker.recv(rx))
    try await worker.send(tx, 'second')
    let unsent = spawn(worker.send(tx, 'never'))
    let sent = spawn(worker.send(tx, 'third'))
    await time.sleep(time.milliseconds(1))
    cancel(unsent)
    print(try await worker.recv(rx))
    try await sent
    print(try await worker.recv(rx))
    let _ = worker.send(tx, 'never awaited')
    worker.close(tx)
    print(try await worker.recv(rx))
    return Ok(None)
"""
    run_everywhere(tmp_path, IMPORTS + source, "first\nsecond\nthird\nNone\n")


def test_a_trap_closes_the_ends_of_the_worker(tmp_path: Path) -> None:
    source = """record Holder:
    ends: list[Sender[string]]

let kept: list[Holder] = []

async fn broken(job: tuple[Sender[string], Receiver[string]]) -> None:
    let (tx, rx) = job
    kept.append(Holder { ends: [tx] })
    let waiting = spawn(worker.recv(rx))
    let _ = await worker.send(tx, 'before')
    let full = spawn(worker.send(tx, 'not sent'))
    await time.sleep(time.milliseconds(20))
    print([1].get(5))

async fn main() -> Result[None, WorkerError]:
    let (failed, rx, back) = try start()
    let _ = await worker.join(failed)
    print(try await worker.recv(rx))
    print(try await worker.recv(rx))
    print(await worker.send(back, 'x'))
    return Ok(None)

fn start() -> Result[tuple[Worker[None], Receiver[string], Sender[string]], WorkerError]:
    let (tx, rx) = try worker.channel[string](1)
    let (back, input) = try worker.channel[string](1)
    return Ok((try worker.spawn(broken, (tx, input)), rx, back))
"""
    message = "worker trapped: Runtime error: list.get: index 5 out of range for length 1\n"
    result = run(build(tmp_path, IMPORTS + source))
    assert (result.returncode, result.stdout, result.stderr) == (0, f"before\nNone\n{CLOSED}\n", message)
    run_with_tsan(tmp_path, result.stdout, stderr=message)


def test_a_trap_with_a_waiting_message_that_holds_its_own_channel(tmp_path: Path) -> None:
    source = """enum Command:
    Reply { out: Sender[Command] }
    Stop

async fn broken(out: Sender[Command]) -> None:
    let first = spawn(worker.send(out, Command.Reply { out: out }))
    let second = spawn(worker.send(out, Command.Reply { out: out }))
    await time.sleep(time.milliseconds(1))
    print([1].get(5))

async fn main() -> Result[None, WorkerError]:
    let rx = try start()
    let first = try await worker.recv(rx)
    print(first is None)
    return Ok(None)

fn start() -> Result[Receiver[Command], WorkerError]:
    let (tx, rx) = try worker.channel[Command](1)
    let _ = try worker.spawn(broken, tx)
    return Ok(rx)
"""
    message = "worker trapped: Runtime error: list.get: index 5 out of range for length 1\n"
    result = run(build(tmp_path, IMPORTS + source))
    assert (result.returncode, result.stdout, result.stderr) == (0, "false\n", message)


def test_the_end_of_a_program_closes_what_a_cycle_holds(tmp_path: Path) -> None:
    source = """class Node:
    out: Sender[int32]
    next: list[Node] = []

    fn new(out: Sender[int32]):
        self.out = out

async fn consume(rx: Receiver[int32]) -> None:
    print(await take(rx))
    print(await take(rx))

async fn main() -> Result[None, WorkerError]:
    let (tx, rx) = try worker.channel[int32](1)
    let _ = try worker.spawn(consume, rx)
    let node = Node(tx)
    node.next.append(node)
    try await worker.send(node.out, 1)
    return Ok(None)
"""
    result = run(build(tmp_path, IMPORTS + source))
    assert (result.returncode, result.stdout, result.stderr) == (0, "1\nNone\n", "")


def test_a_shared_buffer_is_the_same_memory(tmp_path: Path) -> None:
    source = """import std.system.shared as shared
from std.system.shared import SharedBuffer

fn add(job: tuple[SharedBuffer, list[SharedBuffer]]) -> SharedBuffer:
    let (buffer, others) = job
    for _ in 0..1000:
        shared.atomic_add_i64(buffer, 0, 1)
    shared.atomic_add_i64(others.get(0), 8, 1)
    return buffer

async fn main() -> Result[None, WorkerError]:
    return match shared.allocate(16):
        Ok(buffer) => try await count(buffer)
        Err(_) => Ok(None)

async fn count(buffer: SharedBuffer) -> Result[Result[None, WorkerError], WorkerError]:
    let started: list[Worker[SharedBuffer]] = []
    for _ in 0..4:
        started.append(try worker.spawn(add, (buffer, [buffer])))
    for one in started:
        let got = try await worker.join(one)
        print(shared.atomic_load_i64(got, 8) > 0)
    print((shared.atomic_load_i64(buffer, 0), shared.atomic_load_i64(buffer, 8)))
    return Ok(Ok(None))
"""
    run_everywhere(tmp_path, IMPORTS + source, "true\ntrue\ntrue\ntrue\n(4000, 4)\n")


def test_many_workers_and_messages(tmp_path: Path) -> None:
    source = """async fn relay(ends: tuple[Receiver[list[string]], Sender[list[string]]]) -> None:
    let (source, target) = ends
    loop true:
        let words = await take(source)
        if words is list[string]:
            words.append('x')
            let _ = await worker.send(target, words)
        else:
            break

async fn feed(out: Sender[list[string]]) -> None:
    for i in 0..300:
        let _ = await worker.send(out, [`{i}`])

async fn main() -> Result[None, WorkerError]:
    let last = try chain()
    let count = 0
    let total: int64 = 0
    loop true:
        let words = try await worker.recv(last)
        if words is None:
            break
        count += 1
        total += len(words ?? [])
    print((count, total))
    return Ok(None)

fn chain() -> Result[Receiver[list[string]], WorkerError]:
    let (first, rx) = try worker.channel[list[string]](2)
    let last = rx
    for _ in 0..12:
        let (tx, next) = try worker.channel[list[string]](2)
        let _ = try worker.spawn(relay, (last, tx))
        last := next
    let _ = try worker.spawn(feed, first)
    return Ok(last)
"""
    run_everywhere(tmp_path, IMPORTS + source, "(300, 3900)\n")
