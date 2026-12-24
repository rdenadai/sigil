"""Closing `std.net` streams and cancelling their operations, natively and under AddressSanitizer.

Coverage program: docs/examples/04-expert/21-async-await.sl.
"""

import socket
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.net.servers import BIG_MAIN, DOUBLED, MAIN, check, echo, receive_all, reset, serve

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# Prints the outcome of a Task, or that awaiting it was cancelled.
WATCH = (
    "async fn watch(name: string, task: Task[Result[None, NetError]]) -> None:\n"
    "    let outcome = 'cancelled'\n"
    "    try:\n"
    "        outcome := word(await task)\n"
    "    finally:\n"
    "        print(`{name} {outcome}`)\n\n"
)


def late_reader(connection: socket.socket) -> bytes:
    time.sleep(0.5)
    return receive_all(connection)


def test_close_drains_the_accepted_writes(tmp_path: Path) -> None:
    source = (
        WATCH + DOUBLED + MAIN + "    let reading = spawn(net.read(s, 5))\n"
        "    await pause(20)\n"
        "    let first = spawn(net.write(s, doubled('ab', 20)))\n"
        "    let second = spawn(net.write(s, io.encode_utf8('end')))\n"
        "    let closing = spawn(net.close(s))\n"
        # The close takes effect at once, although its Task has not finished.
        "    let closed = word(await net.write(s, io.encode_utf8('late')))\n"
        "    print(`{closed} {shown(await reading)} {shown(await net.read(s, 0))}`)\n"
        "    print(`{word(await net.close(s))} {word(await first)} {word(await second)} {word(await closing)}`)\n"
        "    print(`{word(await net.close(s))} {shown(await net.read(s, 1))} {word(await net.write(s, []))}`)\n"
        "    return Ok(None)\n"
    )
    expected = "Closed Closed Closed\nok ok ok ok\nok Closed Closed\n"
    with serve(late_reader, receive_buffer=4096) as server:
        check(tmp_path, server, source, expected, results=[b"ab" * 2**20 + b"end"])


def test_close_reports_the_first_failed_write(tmp_path: Path) -> None:
    def handler(connection: socket.socket) -> None:
        connection.recv(1)
        time.sleep(0.2)
        reset(connection)

    source = (
        WATCH + BIG_MAIN + "    let first = spawn(net.write(s, zeros))\n"
        "    let second = spawn(net.write(s, io.encode_utf8('x')))\n"
        "    let closing = spawn(net.close(s))\n"
        "    match await closing:\n"
        "        Err(e) => print(`{e.reason} {e.message}`)\n"
        "        _ => print('ok')\n"
        "    print(`{word(await first)} {word(await second)} {word(await net.close(s))}`)\n"
        "    return Ok(None)\n"
    )
    with serve(handler, receive_buffer=4096) as server:
        expected = "ConnectionReset write: connection reset by peer\n" + "ConnectionReset " * 2 + "ConnectionReset\n"
        check(tmp_path, server, source, expected)


@pytest.mark.parametrize("cancelled", ["first", "second"])
def test_close_reports_a_write_cancelled_while_it_drains(tmp_path: Path, cancelled: str) -> None:
    source = (
        WATCH + BIG_MAIN + "    let first = spawn(net.write(s, zeros))\n"
        "    let second = spawn(net.write(s, io.encode_utf8('second')))\n"
        "    let third = spawn(net.write(s, io.encode_utf8('third')))\n"
        "    let closing = spawn(net.close(s))\n"
        f"    cancel({cancelled})\n"
        "    match await closing:\n"
        "        Err(e) => print(`{e.reason} {e.message}`)\n"
        "        _ => print('ok')\n"
        "    await watch('third', third)\n"
        "    print(word(await net.close(s)))\n"
        f"    let _ = spawn(watch('{cancelled}', {cancelled}))\n"
        "    return Ok(None)\n"
    )

    def handler(connection: socket.socket) -> bytes:
        received = late_reader(connection)
        assert (len(received) > 2**24) == (cancelled == "second")
        return received.lstrip(b"0")

    with serve(handler, receive_buffer=4096) as server:
        for_peer = b"secondthird" if cancelled == "first" else b"third"
        expected = "Other { errno: 0 } close: a write was cancelled before it drained\nthird ok\nOther { errno: 0 }\n"
        check(tmp_path, server, source, expected + f"{cancelled} cancelled\n", results=[for_peer])


def test_a_cancelled_close_abandons_the_stream(tmp_path: Path) -> None:
    source = (
        WATCH + BIG_MAIN + "    let big = watch('big', spawn(net.write(s, zeros)))\n"
        "    let small = watch('small', spawn(net.write(s, io.encode_utf8('small'))))\n"
        "    spawn(big)\n"
        "    spawn(small)\n"
        "    await pause(1)\n"
        "    let closing = spawn(net.close(s))\n"
        "    let other = spawn(watch('other', net.close(s)))\n"
        "    await pause(20)\n"
        "    cancel(closing)\n"
        "    print(word(await net.close(s)))\n"
        "    await other\n"
        "    print(`{word(await net.close(s))} {shown(await net.read(s, 1))}`)\n"
        "    return Ok(None)\n"
    )

    def handler(connection: socket.socket) -> bool:
        # Nothing reads until the program has gone, so only the abandoned close can end it.
        time.sleep(0.5)
        return len(receive_all(connection)) < 2**24

    expected = "big cancelled\nsmall cancelled\nother Closed\nClosed\nClosed Closed\n"
    with serve(handler, receive_buffer=4096) as server:
        check(tmp_path, server, source, expected, results=[True])


def test_cancelling_the_last_awaiter_of_a_close_abandons_the_stream(tmp_path: Path) -> None:
    source = (
        WATCH + BIG_MAIN + "    let sent = spawn(watch('write', net.write(s, zeros)))\n"
        "    let closing = spawn(watch('close', net.close(s)))\n"
        "    await pause(20)\n"
        "    cancel(closing)\n"
        "    await pause(20)\n"
        "    print(word(await net.close(s)))\n"
        "    return Ok(None)\n"
    )
    with serve(late_reader, receive_buffer=4096) as server:
        check(tmp_path, server, source, "close cancelled\nwrite cancelled\nClosed\n")


def test_cancelled_reads_leave_the_bytes_for_the_next_reader(tmp_path: Path) -> None:
    source = (
        "async fn reader(s: TcpStream, name: string, count: int32) -> None:\n"
        "    let text = shown(await net.read(s, count))\n"
        "    print(`{name} {text}`)\n\n" + MAIN + "    let first = spawn(reader(s, 'first', 3))\n"
        "    let second = spawn(net.read(s, 3))\n"
        "    let third = spawn(reader(s, 'third', 3))\n"
        "    let cold = net.read(s, 3)\n"
        "    cancel(cold)\n"
        "    await pause(20)\n"
        "    cancel(second)\n"
        "    cancel(first)\n"
        "    await pause(1)\n"
        "    try await net.write(s, io.encode_utf8('abcdef'))\n"
        "    await third\n"
        "    cancel(third)\n"
        "    await reader(s, 'fourth', 3)\n"
        # With no reader left, a later one starts the socket again.
        "    let last = spawn(net.read(s, 3))\n"
        "    await pause(1)\n"
        "    cancel(last)\n"
        "    try await net.write(s, io.encode_utf8('g'))\n"
        "    await reader(s, 'fifth', 3)\n"
        "    return Ok(None)\n"
    )
    with serve(echo) as server:
        check(tmp_path, server, source, "third 'abc'\nfourth 'def'\nfifth 'g'\n")


def test_a_cancelled_write_stops_and_the_next_one_follows(tmp_path: Path) -> None:
    source = (
        WATCH + BIG_MAIN + "    let big = spawn(net.write(s, zeros))\n"
        "    let watching = spawn(watch('big', big))\n"
        "    let queued = spawn(net.write(s, io.encode_utf8('queued')))\n"
        "    let last = spawn(net.write(s, io.encode_utf8('last')))\n"
        "    let tail = spawn(net.write(s, io.encode_utf8('tail')))\n"
        "    await pause(50)\n"
        "    cancel(queued)\n"
        "    cancel(tail)\n"
        "    let next = spawn(net.write(s, io.encode_utf8('next')))\n"
        "    cancel(big)\n"
        "    print(word(await last))\n"
        "    print(word(await next))\n"
        # The abandoned snapshot no longer blocks an oversized write.
        "    print(word(await net.write(s, doubled('1', 21))))\n"
        # These writes were cancelled before the close, so it has nothing to report.
        "    print(word(await net.close(s)))\n"
        "    return Ok(None)\n"
    )

    def handler(connection: socket.socket) -> bytes:
        received = late_reader(connection)
        assert 0 < received.count(b"0") < 2**24
        return received.lstrip(b"0").rstrip(b"1") + str(received.count(b"1")).encode()

    with serve(handler, receive_buffer=4096) as server:
        expected = "big cancelled\nok\nok\nok\nok\n"
        check(tmp_path, server, source, expected, results=[b"lastnext" + str(2**21).encode()])


def test_cancelling_main_releases_every_pending_operation(tmp_path: Path) -> None:
    # The join scope cancels its members in one pass: no stop callback may finish another member.
    body = BIG_MAIN.replace("async fn main()", "async fn work()") + (
        "    let reading = spawn(net.read(s, 5))\n"
        "    let first = spawn(net.write(s, zeros))\n"
        "    let second = spawn(net.write(s, io.encode_utf8('x')))\n"
        "    let closing = spawn(net.close(s))\n"
        "    let other = spawn(net.close(s))\n"
        "    try await first\n"
        "    return Ok(None)\n\n"
    )
    source = (
        body + "async fn stop(task: Task[Result[None, NetError]]) -> None:\n"
        "    await pause(50)\n"
        "    cancel(task)\n\n"
        "async fn main() -> Result[None, NetError]:\n"
        "    let task = spawn(work())\n"
        "    spawn(stop(task))\n"
        "    return await task\n"
    )
    with serve(late_reader, receive_buffer=4096) as server:
        check(tmp_path, server, source, "", exit_code=1, stderr="cancelled\n")
