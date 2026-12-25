"""Reads and writes of `std.network.net` against loopback servers, natively and under AddressSanitizer.

Coverage program: docs/examples/04-expert/21-async-await.sl.
"""

import random
import resource
import socket
import threading
import time
from hashlib import sha256
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, ROOT, binaries, run_asan_binary
from tests.e2e.net.servers import DOUBLED, IMPORTS, MAIN, check, echo, receive_all, reset, serve

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_binary_data_comes_back_in_small_reads(tmp_path: Path) -> None:
    source = MAIN + (
        "    let sent: list[byte] = []\n"
        "    for i in 0..1000:\n        sent.append(byte(i % 256))\n"
        "    try await net.write(s, sent)\n"
        "    let got: list[byte] = []\n"
        "    let reads = 0\n"
        "    loop len(got) < 1000:\n"
        "        let part = (try await net.read(s, 7)) ?? []\n"
        "        assert len(part) >= 1 and len(part) <= 7\n"
        "        for value in part:\n            got.append(value)\n"
        "        reads++\n"
        "    print(`{got == sent} {reads >= 143}`)\n"
        "    return Ok(None)\n"
    )
    with serve(echo) as server:
        check(tmp_path, server, source, "true true\n")


def test_read_exact_waits_for_every_byte(tmp_path: Path) -> None:
    def handler(connection: socket.socket) -> None:
        for part in (b"ab", b"cd", b"e" * 200_000, b"xyz"):
            connection.sendall(part)
            time.sleep(0.02)
        connection.shutdown(socket.SHUT_WR)
        receive_all(connection)

    source = (
        "fn exact(result: Result[list[byte], NetError]) -> string:\n"
        "    return match result:\n        Err(e) => `{e.reason}: {e.message}`\n"
        "        Ok(data) => data.len() < 10 ? encoding.from_utf8_lossy(data) : string(data.len())\n\n"
        + MAIN
        + "    print(exact(await net.read_exact(s, 3)))\n"
        "    print(exact(await net.read_exact(s, 0)))\n"
        "    print(exact(await net.read_exact(s, -1)))\n"
        "    print(exact(await net.read_exact(s, 200001)))\n"
        # The count reserves nothing.
        "    print(exact(await net.read_exact(s, 9223372036854775807)))\n"
        "    print(exact(await net.read_exact(s, 1)))\n"
        "    try await net.close(s)\n"
        "    print(exact(await net.read_exact(s, 1)))\n"
        "    return Ok(None)\n"
    )
    expected = (
        "abc\n\nInvalidArgument: read_exact: the count must not be negative\n200001\n"
        "Closed: read_exact: expected 9223372036854775807 bytes but the peer finished after 3\n"
        "Closed: read_exact: expected 1 byte but the peer finished after 0\n"
        "Closed: read: the stream is closed\n"
    )
    with serve(handler) as server:
        check(tmp_path, server, source, expected)


def test_read_exact_keeps_the_order_of_many_pieces(tmp_path: Path) -> None:
    data = random.Random(5).randbytes(300_000)

    def handler(connection: socket.socket) -> bytes:
        connection.sendall(data)
        return receive_all(connection)

    source = MAIN + (
        "    try await net.write(s, try await net.read_exact(s, 300000))\n    try await net.close(s)\n    return Ok(None)\n"
    )
    with serve(handler) as server:
        check(tmp_path, server, source, "", results=[data])


def test_zero_reads_and_a_sticky_end(tmp_path: Path) -> None:
    def handler(connection: socket.socket) -> bytes:
        connection.sendall(b"abc")
        connection.shutdown(socket.SHUT_WR)
        return receive_all(connection)

    source = MAIN + (
        "    print(shown(await net.read(s, 0)))\n"
        "    print(shown(await net.read(s, 2)))\n"
        "    print(shown(await net.read(s, 0)))\n"
        "    print(shown(await net.read(s, 2)))\n"
        # Both wait when the end arrives, so both see it.
        "    let first = spawn(net.read(s, 5))\n"
        "    let second = spawn(net.read(s, 5))\n"
        "    print(`{shown(await first)} {shown(await second)}`)\n"
        "    print(`{shown(await net.read(s, 5))} {shown(await net.read(s, 0))}`)\n"
        "    print(shown(await net.read(s, -1)))\n"
        # The other direction is still open.
        "    try await net.write(s, encoding.utf8('still here'))\n"
        "    print(word(await net.close(s)))\n"
        "    return Ok(None)\n"
    )
    expected = "''\n'ab'\n''\n'c'\nEOF EOF\nEOF EOF\nInvalidArgument\nok\n"
    with serve(handler) as server:
        check(tmp_path, server, source, expected, results=[b"still here"])


def test_readers_and_writers_are_served_in_order(tmp_path: Path) -> None:
    def handler(connection: socket.socket) -> bytes:
        received = connection.recv(11, socket.MSG_WAITALL)
        time.sleep(0.2)  # the program prints the results of its writes first
        connection.sendall(b"aabbbcccc")
        return received + receive_all(connection)

    source = (
        "async fn reader(s: TcpStream, name: string, count: int32) -> None:\n"
        "    print(`{name} {shown(await net.read(s, count))}`)\n\n"
        + MAIN
        # The reads wait first, so the writes must progress while they do.
        + "    let readers = [reader(s, 'x', 2), reader(s, 'y', 3), reader(s, 'z', 4)]\n"
        "    for task in readers:\n        spawn(task)\n"
        "    await pause(20)\n"
        "    let writes: list[Task[Result[None, NetError]]] = []\n"
        "    for text in ['one', 'two', '', 'three']:\n"
        "        writes.append(spawn(net.write(s, encoding.utf8(text))))\n"
        "    for task in writes:\n        print(word(await task))\n"
        "    for task in readers:\n        await task\n"
        "    return Ok(None)\n"
    )
    expected = "ok\n" * 4 + "x 'aa'\ny 'bbb'\nz 'cccc'\n"
    with serve(handler) as server:
        check(tmp_path, server, source, expected, results=[b"onetwothree"])


def test_an_oversized_write_and_the_echo_progress_together(tmp_path: Path) -> None:
    size = 2**24  # more than both socket buffers hold, so a blocked direction would hang
    source = (
        DOUBLED + "async fn drain(s: TcpStream, size: int32) -> Result[int32, NetError]:\n"
        "    let total = 0\n"
        "    loop total < size:\n"
        "        total += int32(len((try await net.read(s, 1000000)) ?? []))\n"
        "    return Ok(total)\n\n"
        + MAIN
        + f"    let reading = spawn(drain(s, {size}))\n"
        + "    try await net.write(s, doubled('x', 24))\n"
        "    print(try await reading)\n"
        "    return Ok(None)\n"
    )
    with serve(echo) as server:
        check(tmp_path, server, source, f"{size}\n")


def test_a_write_keeps_the_bytes_it_was_given(tmp_path: Path) -> None:
    source = MAIN + (
        "    let data = encoding.utf8('original')\n"
        "    let sent = spawn(net.write(s, data))\n"
        "    data.set(0, byte(88))\n"
        "    data.append(byte(33))\n"
        "    try await sent\n"
        "    let again = net.write(s, data)\n"
        "    data.clear()\n"
        "    try await again\n"
        "    print(len(data))\n"
        "    return Ok(None)\n"
    )
    with serve(receive_all) as server:
        # A cold write has not started, so it sees the cleared list.
        check(tmp_path, server, source, "0\n", results=[b"original"])


def test_backpressure_while_the_peer_does_not_read(tmp_path: Path) -> None:
    size = 2**24
    release = threading.Event()

    def handler(connection: socket.socket) -> bytes | None:
        # A second connection lets the first one go on.
        if connection.recv(1, socket.MSG_PEEK) == b"1":
            release.set()
            return None
        assert release.wait(20)
        release.clear()
        received = receive_all(connection)
        assert received[:size] == b"0" * size
        return received[size:]

    source = (
        DOUBLED + MAIN + "    let big = doubled('0', 24)\n"
        "    let first = spawn(net.write(s, big))\n"
        # The oversized write takes one of 16 places.
        "    let small: list[Task[Result[None, NetError]]] = []\n"
        "    for i in 0..15:\n        small.append(spawn(net.write(s, encoding.utf8(`{i},`))))\n"
        "    print(word(await net.write(s, encoding.utf8('rejected'))))\n"
        "    print(word(await net.write(s, big)))\n"
        # Cancelling a queued write frees its place for one write, but not for an oversized one.
        "    cancel(small.get(3))\n"
        "    print(word(await net.write(s, big)))\n"
        "    let late = spawn(net.write(s, encoding.utf8('late')))\n"
        "    print(word(await net.write(s, encoding.utf8('rejected'))))\n"
        "    let other = try await net.connect('127.0.0.1', PORT)\n"
        "    try await net.write(other, [byte(49)])\n"
        "    print(word(await first))\n"
        "    for i in 0..15:\n"
        "        if i != 3:\n            try await small.get(i)\n"
        "    try await late\n"
        "    print(word(await net.write(s, encoding.utf8('.'))))\n"
        "    print(word(await net.close(s)))\n"
        "    return Ok(None)\n"
    )
    tail = ",".join(str(i) for i in range(15) if i != 3) + ",late."
    with serve(handler, receive_buffer=4096) as server:
        check(tmp_path, server, source, "Backpressure\n" * 4 + "ok\n" * 3, results=[tail.encode()])


def test_many_chunks_of_several_writes_arrive_in_order(tmp_path: Path) -> None:
    def handler(connection: socket.socket) -> str:
        time.sleep(0.2)
        return sha256(receive_all(connection)).hexdigest()

    source = (
        DOUBLED + MAIN + "    let writes: list[Task[Result[None, NetError]]] = []\n"
        "    for i in 0..5:\n        writes.append(spawn(net.write(s, doubled(`{i}abc`, 13 + i))))\n"
        "    for task in writes:\n        try await task\n"
        "    print(word(await net.close(s)))\n"
        "    return Ok(None)\n"
    )
    digest = sha256(b"".join(f"{i}abc".encode() * 2 ** (13 + i) for i in range(5))).hexdigest()
    with serve(handler, receive_buffer=4096) as server:
        check(tmp_path, server, source, "ok\n", results=[digest])


def test_a_reset_is_an_error_and_never_a_clean_end(tmp_path: Path) -> None:
    def handler(connection: socket.socket) -> None:
        connection.recv(2)
        reset(connection)

    source = MAIN + (
        "    let first = spawn(net.read(s, 5))\n"
        "    let second = spawn(net.read(s, 5))\n"
        "    try await net.write(s, encoding.utf8('go'))\n"
        "    match await first:\n"
        "        Err(e) => print(`{e.reason} {e.message}`)\n"
        "        _ => print('read')\n"
        "    print(`{shown(await second)} {shown(await net.read(s, 5))}`)\n"
        # Writing to a closed connection raises SIGPIPE, which must not end the program.
        "    print(word(await net.write(s, [byte(1)])))\n"
        "    print(word(await net.write(s, [byte(1)])))\n"
        "    print(word(await net.close(s)))\n"
        "    return Ok(None)\n"
    )
    expected = (
        "ConnectionReset read: connection reset by peer\nConnectionReset ConnectionReset\n"
        "ConnectionReset\nConnectionReset\nok\n"
    )
    with serve(handler) as server:
        check(tmp_path, server, source, expected)


def test_writing_without_reading_survives_a_closed_peer(tmp_path: Path) -> None:
    def handler(connection: socket.socket) -> None:
        connection.recv(2)
        reset(connection)

    source = MAIN + (
        "    try await net.write(s, encoding.utf8('go'))\n"
        "    let code = 'ok'\n"
        "    loop code == 'ok':\n"
        "        await pause(5)\n"
        "        code := word(await net.write(s, [byte(1)]))\n"
        "    print(`{code} {word(await net.write(s, [byte(1)]))}`)\n"
        "    return Ok(None)\n"
    )
    with serve(handler) as server:
        check(tmp_path, server, source, "ConnectionReset ConnectionReset\n")


def test_two_connections_wait_at_the_same_time(tmp_path: Path) -> None:
    both = threading.Barrier(2)

    def handler(connection: socket.socket) -> None:
        name = connection.recv(1)
        # No connection gets its answer before the other one has asked.
        both.wait(timeout=20)
        connection.sendall(name)

    source = IMPORTS + (
        "async fn ask(name: string) -> Result[string, NetError]:\n"
        "    let s = try await net.connect('127.0.0.1', PORT)\n"
        "    try await net.write(s, encoding.utf8(name))\n"
        "    let answer = (try await net.read(s, 10)) ?? []\n"
        "    return Ok(encoding.from_utf8_lossy(answer))\n\n"
        "async fn main() -> Result[None, NetError]:\n"
        "    let a = spawn(ask('a'))\n"
        "    let b = spawn(ask('b'))\n"
        "    print(try await a)\n"
        "    print(try await b)\n"
        "    return Ok(None)\n"
    )
    with serve(handler) as server:
        for binary in binaries(tmp_path, source.replace("PORT", str(server.port))):
            result = run_asan_binary(binary)
            assert (result.returncode, result.stdout) == (0, "a\nb\n"), result.stderr


def test_waiting_for_the_peer_uses_no_cpu(tmp_path: Path) -> None:
    def handler(connection: socket.socket) -> None:
        # The write below fills this connection and then waits too.
        time.sleep(1.5)
        receive_all(connection)

    source = IMPORTS + (
        DOUBLED + MAIN.replace("PORT", "{port}") + "    let reading = spawn(net.read(s, 5))\n"
        "    try await net.write(s, doubled('y', 23))\n"
        "    print(word(await net.close(s)))\n"
        "    print(shown(await reading))\n"
        "    return Ok(None)\n"
    )
    with serve(handler, receive_buffer=4096) as server:
        binary = binaries(tmp_path, source.replace("{port}", str(server.port)))[0]
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        started = time.perf_counter()
        result = run_asan_binary(binary)
        elapsed = time.perf_counter() - started
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
    assert (result.returncode, result.stdout) == (0, "ok\nClosed\n"), result.stderr
    assert elapsed >= 1.4
    # Polling in a loop would use the whole wait.
    assert after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime < 0.7


def test_the_example_of_the_user_guide_runs(tmp_path: Path) -> None:
    guide = (ROOT / "docs/lang/04-expert/02-async.md").read_text()
    [example] = [block for block in guide.split("```sigil\n")[1:] if "import std.network.net" in block]
    program = example.split("```")[0].replace("'example.com', 80", "'127.0.0.1', PORT")

    def handler(connection: socket.socket) -> bytes:
        request = b""
        while not request.endswith(b"\r\n\r\n"):
            request += connection.recv(100)
        connection.sendall(b"HTTP/1.0 200 OK\r\n\r\n" + b"x" * 10_000)
        return request

    with serve(handler) as server:
        for binary in binaries(tmp_path, program.replace("PORT", str(server.port))):
            result = run_asan_binary(binary)
            assert (result.returncode, result.stderr) == (0, ""), result.stderr
            assert result.stdout.split() == ["HTTP/1.0", "200", "OK", "x" * 10_000]
            assert server.take_results() == [b"GET / HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n"]
