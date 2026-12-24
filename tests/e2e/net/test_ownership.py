"""Lifetime of `TcpStream` values, natively and under AddressSanitizer.

Coverage program: docs/examples/04-expert/21-async-await.sl.
"""

import socket
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.net.servers import DOUBLED, MAIN, check, echo, receive_all, serve

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_dropping_the_last_alias_ends_pending_operations(tmp_path: Path) -> None:
    source = (
        "async fn read_for(task: Task[Result[Option[list[byte]], NetError]]) -> None:\n"
        "    print(shown(await task))\n\n"
        "async fn write_for(task: Task[Result[None, NetError]]) -> None:\n"
        "    try:\n"
        "        print(word(await task))\n"
        "    finally:\n"
        "        print('write ended')\n\n" + DOUBLED + "async fn start() -> Result[list[Task[None]], NetError]:\n"
        "    let zeros = doubled('0', 24)\n"
        "    let s = try await net.connect('127.0.0.1', PORT)\n"
        "    let alias = s\n"
        "    let tasks = [read_for(spawn(net.read(s, 5))), write_for(spawn(net.write(s, zeros)))]\n"
        "    tasks.append(write_for(spawn(net.write(alias, io.encode_utf8('queued')))))\n"
        # Both are still cold when the stream goes away.
        "    tasks.append(read_for(net.read(s, 5)))\n"
        "    tasks.append(write_for(net.close(s)))\n"
        "    for i in 0..3:\n        spawn(tasks.get(i))\n"
        "    await pause(20)\n"
        "    print('dropping')\n"
        "    return Ok(tasks)\n\n"
        "async fn main() -> Result[None, NetError]:\n"
        "    let tasks = try await start()\n"
        "    await tasks.get(0)\n"
        "    await tasks.get(3)\n"
        "    await tasks.get(4)\n"
        "    return Ok(None)\n"
    )

    def handler(connection: socket.socket) -> bool:
        time.sleep(0.5)
        return len(receive_all(connection)) < 2**24

    expected = "dropping\nClosed\nwrite ended\nwrite ended\nClosed\nClosed\nwrite ended\n"
    with serve(handler, receive_buffer=4096) as server:
        check(tmp_path, server, source, expected, results=[True])


def test_a_scheduled_close_outlives_the_last_alias(tmp_path: Path) -> None:
    source = (
        DOUBLED + "async fn send() -> Result[None, NetError]:\n"
        "    let s = try await net.connect('127.0.0.1', PORT)\n"
        "    spawn(net.write(s, doubled('ab', 21)))\n"
        "    spawn(net.close(s))\n"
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
        "let held = lambda text: string -> Task[Result[None, NetError]] => net.write(s, io.encode_utf8(text))\n    try await held('')",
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
        "    try await net.write(stream, io.encode_utf8('hi'))\n"
        "    print(shown(await net.read(stream, 10)))\n"
        "    return Ok(None)\n\n"
        "async fn session() -> Result[None, NetError]:\n"
        "    return await use(try await net.connect('127.0.0.1', PORT))\n\n"
        "async fn main() -> Result[None, NetError]:\n"
        "    try await session()\n"
        # The server answers the second connection only after the first one closed.
        "    let s = try await net.connect('127.0.0.1', PORT)\n"
        "    try await net.write(s, io.encode_utf8('?'))\n"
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
        "    try await net.write(kept.get(0), io.encode_utf8('global'))\n"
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
        "    tasks.append(net.write(alias, io.encode_utf8(`{value}`)))\n"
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
