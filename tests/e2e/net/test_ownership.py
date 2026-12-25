"""Lifetime of `TcpStream` values, natively and under AddressSanitizer.

Coverage program: docs/examples/04-expert/21-async-await.sl.
"""

import socket
import threading
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.net.servers import DOUBLED, MAIN, check, echo, receive_all, serve

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_a_task_keeps_a_stream_without_a_name(tmp_path: Path) -> None:
    source = (
        "async fn dial() -> Result[TcpStream, NetError]:\n"
        "    return await net.connect('127.0.0.1', PORT)\n\n"
        "async fn start() -> Result[list[Task[Result[Option[list[byte]], NetError]]], NetError]:\n"
        "    let s = try await dial()\n"
        "    try await net.write(s, encoding.utf8('abcd'))\n"
        # Two reads that wait, a cold one, and one that nobody ever starts.
        "    return Ok([spawn(net.read(s, 2)), spawn(net.read(s, 2)), net.read(s, 2), net.read(s, 2)])\n\n"
        "async fn main() -> Result[None, NetError]:\n"
        "    print(word(await net.close(try await dial())))\n"
        "    print(word(await net.write(try await dial(), encoding.utf8('text'))))\n"
        "    let tasks = try await start()\n"
        "    print(shown(await tasks.get(0)))\n"
        "    print(shown(await tasks.get(1)))\n"
        "    print(shown(await tasks.get(2)))\n"
        "    let server = try await net.listen('127.0.0.1', 0)\n"
        "    let client = try await net.connect('127.0.0.1', net.port(server))\n"
        "    print(word(await net.close(try await net.accept(server))))\n"
        "    print(shown(await net.read(client, 1)))\n"
        "    return Ok(None)\n"
    )

    def handler(connection: socket.socket) -> bytes:
        data = connection.recv(10)
        if data == b"abcd":
            connection.sendall(b"abcdef")
            receive_all(connection)
        return data

    with serve(handler) as server:
        check(tmp_path, server, source, "ok\nok\n'ab'\n'cd'\n'ef'\nok\nEOF\n", results=[b"", b"text", b"abcd"])


def test_a_stream_closes_when_the_last_task_that_names_it_is_cancelled(tmp_path: Path) -> None:
    source = (
        DOUBLED + "async fn start() -> Result[list[Task[None]], NetError]:\n"
        "    let zeros = doubled('0', 24)\n"
        "    let s = try await net.connect('127.0.0.1', PORT)\n"
        "    let reading = spawn(net.read(s, 5))\n"
        "    let writing = spawn(net.write(s, zeros))\n"
        "    return Ok([ends(reading), ends_too(writing)])\n\n"
        "async fn ends(task: Task[Result[Option[list[byte]], NetError]]) -> None:\n"
        "    await pause(20)\n    cancel(task)\n\n"
        "async fn ends_too(task: Task[Result[None, NetError]]) -> None:\n"
        "    await pause(40)\n    cancel(task)\n\n"
        "async fn main() -> Result[None, NetError]:\n"
        "    for task in try await start():\n        await task\n"
        "    print('cancelled')\n"
        # Without the end of the first connection, its handler waits, and so does the program.
        "    let s = try await net.connect('127.0.0.1', PORT)\n"
        "    print(shown(await net.read(s, 10)))\n"
        "    return Ok(None)\n"
    )
    ended = threading.Event()
    connections = iter(["first", "second"] * 2)  # The program runs twice.

    def handler(connection: socket.socket) -> bool:
        if next(connections) == "first":
            time.sleep(0.5)
            size = len(receive_all(connection))
            ended.set()
            return size < 2**24
        connection.sendall(b"ended" if ended.wait(10) else b"open")
        ended.clear()
        return True

    with serve(handler, receive_buffer=4096) as server:
        check(tmp_path, server, source, "cancelled\n'ended'\n", results=[True, True])


def test_a_scheduled_close_outlives_the_last_alias(tmp_path: Path) -> None:
    source = (
        DOUBLED + "async fn send() -> Result[None, NetError]:\n"
        "    let s = try await net.connect('127.0.0.1', PORT)\n"
        "    let _ = spawn(net.write(s, doubled('ab', 21)))\n"
        "    let _ = spawn(net.close(s))\n"
        "    return Ok(None)\n\n"
        "async fn main() -> Result[None, NetError]:\n"
        "    return await send()\n"
    )

    def handler(connection: socket.socket) -> int:
        time.sleep(0.2)
        return receive_all(connection).count(b"ab")

    with serve(handler, receive_buffer=4096) as server:
        check(tmp_path, server, source, "", results=[2**21])


HOLDERS = {
    "list": ("", "let held = [make(s)]", "held.get(0)"),
    "map": ("", "let held = {{'a': s}}\n    held.set('b', s)", "held.get('b', s)"),
    "tuple": ("", "let held = (s, 'x')\n    let (kept, _) = held", "kept"),
    "option": ("", "let held: Option[TcpStream] = s", "held ?? s"),
    "result": ("", "let held: Result[TcpStream, NetError] = Ok(s)", "try held"),
    "union": ("", "let held: Union[TcpStream, int32] = s\n    assert held is TcpStream", "held"),
    "array": ("", "let held: array[TcpStream, 2] = ![s, s]\n    let other = held", "first_of(other)"),
    "record": (
        "record Box:\n    stream: TcpStream\n    name: string\n\n",
        "let held = Box { stream: s, name: 'n' }",
        "held.stream",
    ),
    "class": (
        "class Client:\n    stream: TcpStream\n\n    fn new(stream: TcpStream) -> None:\n"
        "        self.stream = stream\n\n    fn again(self) -> TcpStream:\n        return self.stream\n\n",
        "let held = Client(s)\n    held.stream := s",
        "held.again()",
    ),
    "closure": (
        "",
        "let held = lambda text: string -> Task[Result[None, NetError]] => net.write(s, encoding.utf8(text))\n    try await held('')",
        "s",
    ),
}


@pytest.mark.parametrize("holder", HOLDERS)
def test_a_held_stream_stays_open_and_closes_with_its_holder(tmp_path: Path, holder: str) -> None:
    declarations, hold, use = HOLDERS[holder]
    source = (
        declarations + "fn make(s: TcpStream) -> TcpStream:\n    return s\n\n"
        "fn first_of(streams: array[TcpStream, 2]) -> TcpStream:\n"
        "    for stream in streams:\n        return stream\n"
        "    return first_of(streams)\n\n"
        "async fn use(s: TcpStream) -> Result[None, NetError]:\n"
        f"    {hold.replace('{{', '{').replace('}}', '}')}\n"
        "    await pause(1)\n"
        f"    let stream = {use}\n"
        "    try await net.write(stream, encoding.utf8('hi'))\n"
        "    print(shown(await net.read(stream, 10)))\n"
        "    return Ok(None)\n\n"
        "async fn session() -> Result[None, NetError]:\n"
        "    return await use(try await net.connect('127.0.0.1', PORT))\n\n"
        "async fn main() -> Result[None, NetError]:\n"
        "    try await session()\n"
        # The server answers the second connection only after the first one closed.
        "    let s = try await net.connect('127.0.0.1', PORT)\n"
        "    try await net.write(s, encoding.utf8('?'))\n"
        "    print(shown(await net.read(s, 10)))\n"
        "    return Ok(None)\n"
    )
    closed: list[int] = []

    def handler(connection: socket.socket) -> None:
        data = connection.recv(10)
        if data == b"?":
            for _ in range(100):
                if closed:
                    break
                time.sleep(0.02)
            connection.sendall(b"closed" if closed else b"open")
            closed.clear()
        else:
            connection.sendall(data)
            receive_all(connection)
            closed.append(1)

    with serve(handler) as server:
        check(tmp_path, server, source, "'hi'\n'closed'\n")


def test_streams_that_outlive_main_are_closed_at_the_exit(tmp_path: Path) -> None:
    source = (
        "class Node:\n    stream: TcpStream\n    next: Option[Node]\n\n"
        "    fn new(stream: TcpStream) -> None:\n        self.stream = stream\n        self.next = None\n\n"
        "let kept: list[TcpStream] = []\n\n"
        "async fn main() -> Result[None, NetError]:\n"
        "    kept.append(try await net.connect('127.0.0.1', PORT))\n"
        "    try await net.write(kept.get(0), encoding.utf8('global'))\n"
        "    print('done')\n"
        "    return Ok(None)\n"
    )
    with serve(receive_all) as server:
        check(tmp_path, server, source, "done\n", results=[b"global"])


def test_each_resume_of_a_handler_holds_the_stream(tmp_path: Path) -> None:
    source = (
        "effect Choice:\n    fn pick() -> int32:\n        ...\n\n"
        "fn queue(s: TcpStream, tasks: list[Task[Result[None, NetError]]]) -> int32 & {Choice}:\n"
        "    let alias = s\n"
        "    let value = perform Choice.pick()\n"
        "    tasks.append(net.write(alias, encoding.utf8(`{value}`)))\n"
        "    return value\n\n"
        "fn both(s: TcpStream, tasks: list[Task[Result[None, NetError]]]) -> int32:\n"
        "    return handle queue(s, tasks):\n"
        "        effect Choice.pick():\n"
        "            let first: int32 = resume 1\n"
        "            let second: int32 = resume 2\n"
        "            return first + second\n\n" + MAIN + "    let tasks: list[Task[Result[None, NetError]]] = []\n"
        "    print(both(s, tasks))\n"
        "    for task in tasks:\n        try await task\n"
        "    print(shown(await net.read(s, 1)))\n"
        "    print(shown(await net.read(s, 1)))\n"
        "    print(word(await net.close(s)))\n"
        "    return Ok(None)\n"
    )
    with serve(echo) as server:
        check(tmp_path, server, source, "3\n'1'\n'2'\nok\n")
