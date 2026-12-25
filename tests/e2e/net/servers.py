"""Loopback TCP servers for the native `std.network.net` tests. No test leaves the machine."""

from __future__ import annotations

import socket
import struct
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from tests.e2e.native_harness import binaries, run_asan_binary

IMPORTS = (
    "import std.formats.encoding as encoding\nimport std.files.io as io\nimport std.network.net as net\nimport std.chrono.time as time\n"
    "from std.files.io import IoError\n"
    "from std.network.net import NetError, TcpStream\n\n"
    "async fn pause(ms: int64) -> None:\n    await time.sleep(time.milliseconds(ms))\n\n"
    # One word for the outcome of an operation.
    "fn word(result: Result[None, NetError]) -> string:\n"
    "    return match result:\n        Err(e) => `{e.reason}`\n        _ => 'ok'\n\n"
    "fn content(data: Option[list[byte]]) -> string:\n"
    "    if data is list[byte]:\n        return `'{encoding.from_utf8_lossy(data)}'`\n"
    "    return 'EOF'\n\n"
    "fn shown(result: Result[Option[list[byte]], NetError]) -> string:\n"
    "    return match result:\n        Err(e) => `{e.reason}`\n        Ok(data) => content(data)\n        _ => ''\n\n"
)
MAIN = "async fn main() -> Result[None, NetError]:\n    let s = try await net.connect('127.0.0.1', PORT)\n"
# The text, doubled `times` times.
DOUBLED = (
    "fn doubled(text: string, times: int32) -> list[byte]:\n"
    "    let result = text\n"
    "    for i in 0..times:\n        result := `{result}{result}`\n"
    "    return encoding.utf8(result)\n\n"
)
# The same, after it builds `zeros`: 16 MiB, more than the socket buffers of both ends hold, so writing them waits
# for the peer.
BIG_MAIN = DOUBLED + MAIN.replace("\n", "\n    let zeros = doubled('0', 24)\n", 1)

Handler = Callable[[socket.socket], object]


class Server:
    """Runs `handler` in a thread for each connection, and keeps what it returns in `results`."""

    def __init__(self, handler: Handler, listener: socket.socket) -> None:
        self.handler = handler
        self.listener = listener
        self.port = listener.getsockname()[1]
        # The result of each connection, by the order in which they came
        self.results: dict[int, object] = {}
        self.threads: list[threading.Thread] = []
        self.marker: object = None
        self.caught_up = threading.Event()

    def accept(self) -> None:
        while True:
            try:
                connection, address = self.listener.accept()
            except OSError:
                return  # the listener closed
            if address == self.marker:
                connection.close()
                self.caught_up.set()
                continue
            thread = threading.Thread(target=self.handle, args=(connection, len(self.threads)), daemon=True)
            self.threads.append(thread)
            thread.start()

    def handle(self, connection: socket.socket, number: int) -> None:
        with connection:
            connection.settimeout(20)
            result = self.handler(connection)
        if result is not None:
            self.results[number] = result

    def take_results(self) -> list[object]:
        """The results of every connection of the program that just ended."""
        # Its last connections may still wait to be accepted. They come before one made now.
        self.caught_up.clear()
        with socket.socket() as marker:
            marker.bind(("127.0.0.1", 0))
            self.marker = marker.getsockname()
            marker.connect(("127.0.0.1", self.port))
            assert self.caught_up.wait(timeout=20), "the server does not accept connections"
        for thread in self.threads:
            thread.join(timeout=20)
            assert not thread.is_alive(), "the server still waits for the program"
        results = [self.results[number] for number in sorted(self.results)]
        self.results, self.threads = {}, []
        return results


@contextmanager
def serve(handler: Handler, *, receive_buffer: int | None = None) -> Iterator[Server]:
    listener = socket.socket()
    if receive_buffer is not None:
        # Connections inherit it. A small fixed window makes a peer that does not read block its writer soon.
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, receive_buffer)
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    server = Server(handler, listener)
    acceptor = threading.Thread(target=server.accept, daemon=True)
    acceptor.start()
    try:
        yield server
    finally:
        listener.shutdown(socket.SHUT_RDWR)
        listener.close()
        acceptor.join(timeout=20)


def echo(connection: socket.socket) -> None:
    while data := connection.recv(65536):
        connection.sendall(data)


def receive_all(connection: socket.socket) -> bytes:
    """Read until the program closes the connection; a reset counts as the end too."""
    received = bytearray()
    try:
        while data := connection.recv(65536):
            received += data
    except ConnectionResetError:
        pass
    return bytes(received)


def reset(connection: socket.socket) -> None:
    """Close with a reset instead of a clean end."""
    connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    connection.close()


def check(
    tmp_path: Path,
    server: Server,
    source: str,
    expected: str,
    *,
    results: list[object] | None = None,
    exit_code: int = 0,
    stderr: str = "",
) -> None:
    """Run the program natively and under ASan; `PORT` in it is the port of the server."""
    for binary in binaries(tmp_path, IMPORTS + source.replace("PORT", str(server.port))):
        result = run_asan_binary(binary)
        outcome = (result.returncode, result.stdout, result.stderr)
        assert outcome == (exit_code, expected, stderr), outcome
        received = server.take_results()
        if results is not None:
            assert received == results, received
