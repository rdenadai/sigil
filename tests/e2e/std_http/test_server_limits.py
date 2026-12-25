"""How the server of std.network.http treats slow and lost clients, how many it takes, and how it stops.

Coverage program: docs/examples/04-expert/21m-http.sl.
"""

from __future__ import annotations

import http.client
import re
import signal
import socket
import threading
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.std_http.server_process import build, connect, read_all, running, talk

pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """import std.system.env as env
import std.network.http as http
import std.chrono.time as time
from std.network.http import HttpError, HttpReason, Request, Response

class Count:
    left: int64

    fn new(left: int64):
        self.left = left

    pub async fn next(self) -> Result[Option[list[byte]], Error]:
        if self.left == 0:
            return Ok(None)
        self.left -= 1
        await time.sleep(time.milliseconds(10))
        return Ok([b'a', b'b'])

async fn broken() -> Result[Option[list[byte]], Error]:
    await time.sleep(time.milliseconds(20))
    return Err(HttpError { reason: HttpReason.InvalidArgument, message: 'the source broke' })

async fn endless() -> Result[Option[list[byte]], Error]:
    let data: list[byte] = []
    for _ in 0..10000:
        data.append(b'x')
    return Ok(data)

async fn empty() -> Result[Option[list[byte]], Error]:
    return Ok([])

async fn answer(request: Request) -> Result[Response, Error]:
    let path = request.path()
    if path == '/slow':
        await time.sleep(time.seconds(float64(int64(request.url.query.get('s', '1')))))
        return Ok(http.text('slow'))
    if path == '/count':
        let count = Count(int64(request.url.query.get('n', '5')))
        return Ok(http.stream(lambda => count.next()))
    if path == '/broken':
        return Ok(http.stream(broken))
    if path == '/endless':
        return Ok(http.stream(endless))
    if path == '/file':
        return Ok(try http.file(request.url.query.get('name', '')))
    return Ok(http.text(`{(try await request.bytes()).len()}`))

async fn main() -> Result[None, Error]:
    let limits = env.args()
    try await http.serve(answer, port=int32(limits.get(0)), max_clients=int64(limits.get(1)), read_timeout=time.milliseconds(700), write_timeout=time.milliseconds(700), idle_timeout=time.milliseconds(float64(int64(limits.get(2)))), finish_within=time.milliseconds(2500))
    print('saved')
    return Ok(None)
"""
GET = b"GET / HTTP/1.1\r\nHost: h\r\n\r\n"


@pytest.fixture(scope="module")
def binary(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build(tmp_path_factory.mktemp("limits"), PROGRAM)


def ask(path: str) -> bytes:
    return f"GET {path} HTTP/1.1\r\nHost: h\r\n\r\n".encode()


def test_slow_clients(binary: Path) -> None:
    with running(binary, "100", "300") as server:
        started = time.monotonic()
        # The headers have one limit for all of them, so a byte now and then does not help.
        with connect(server.port) as client:
            try:
                for byte in GET[:-2] + b"X-A: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa":
                    client.sendall(bytes([byte]))
                    time.sleep(0.05)
            except (BrokenPipeError, ConnectionResetError):
                pass
            assert time.monotonic() - started < 5
        assert talk(server.port, GET[:20]).startswith(b"HTTP/1.1 408 ")
        # A body has a limit for each piece.
        head = b"POST / HTTP/1.1\r\nHost: h\r\nConnection: close\r\nContent-Length: 10\r\n\r\n"
        assert talk(server.port, head, *[b"x"] * 10, pause=0.15).endswith(b"\r\n\r\n10")
        assert talk(server.port, head + b"x").startswith(b"HTTP/1.1 408 ")
        # Between two requests, and before the first one, a client hears nothing.
        assert talk(server.port, b"") == b""
        assert talk(server.port, GET).count(b"HTTP/1.1 ") == 1
        # A client that leaves in the middle
        connect(server.port).close()
        with connect(server.port) as client:
            client.sendall(head)
    assert server.errors == ""


def test_a_client_that_never_reads(binary: Path) -> None:
    with running(binary, "1", "300") as server:
        with connect(server.port) as client:
            client.sendall(ask("/endless"))
            # It has the only place, and loses it.
            assert talk(server.port, GET).startswith(b"HTTP/1.1 200 ")
    assert server.errors == ""


def test_clients_that_wait_for_a_place(binary: Path) -> None:
    with running(binary, "2", "60000") as server:
        started = time.monotonic()
        answers: list[bytes] = []
        clients = [
            threading.Thread(
                target=lambda: answers.append(
                    talk(server.port, ask("/slow").replace(b"\r\n\r\n", b"\r\nConnection: close\r\n\r\n"))
                )
            )
            for _ in range(4)
        ]
        for client in clients:
            client.start()
        for client in clients:
            client.join(30)
        assert len(answers) == 4 and all(answer.endswith(b"slow") for answer in answers)
        assert time.monotonic() - started > 1.9


def test_streams(binary: Path, tmp_path: Path) -> None:
    page = tmp_path / "page.html"
    page.write_bytes(b"0123456789" * 30_000)
    (tmp_path / "empty.bin").touch()
    with running(binary, "100", "300") as server:
        client = http.client.HTTPConnection("127.0.0.1", server.port, timeout=20)
        client.request("GET", "/count")
        answer = client.getresponse()
        assert answer.headers["transfer-encoding"] == "chunked" and answer.read() == b"ab" * 5
        client.request("GET", f"/file?name={page}")
        answer = client.getresponse()
        assert answer.headers["content-type"] == "text/html; charset=utf-8"
        assert answer.headers["content-length"] == "300000" and answer.read() == page.read_bytes()
        client.request("GET", f"/file?name={tmp_path}/empty.bin")
        assert client.getresponse().read() == b""
        client.close()
        for name in ("missing", ""):
            assert talk(server.port, ask(f"/file?name={tmp_path}/{name}")).startswith(b"HTTP/1.1 500 ")
        # HTTP/1.0 has no chunks, so the end of the connection is the end of the body.
        assert talk(server.port, b"GET /count HTTP/1.0\r\n\r\n").endswith(b"\r\n\r\n" + b"ab" * 5)
        # The client can see that something is missing.
        client.request("GET", "/broken")
        with pytest.raises(http.client.IncompleteRead):
            client.getresponse().read()
    assert re.fullmatch(
        r"http: GET /file: info '.*/missing': .*\nhttp: GET /file: '.*' is not a file\nhttp: GET /broken: the source broke\n",
        server.errors,
    ), server.errors


def test_stopping(binary: Path) -> None:
    with running(binary, "100", "60000") as server:
        idle, busy = connect(server.port), connect(server.port)
        idle.sendall(GET)
        assert idle.recv(1000).endswith(b"\r\n\r\n0")
        busy.sendall(ask("/slow") + GET)
        time.sleep(0.3)
        started = time.monotonic()
        server.process.send_signal(signal.SIGTERM)
        assert read_all(idle) == b"" and time.monotonic() - started < 0.7
        with pytest.raises(OSError):
            connect(server.port)
        # The last answer is whole, and tells the client that no other one follows.
        last = read_all(busy)
        assert last.endswith(b"\r\n\r\nslow") and b"connection: close" in last and last.count(b"HTTP/1.1 ") == 1
        server.output, server.errors = server.process.communicate(timeout=20)
        server.status = server.process.returncode
    assert server.output == "saved\n" and server.errors == ""


def test_an_answer_that_ends_after_the_stop(binary: Path) -> None:
    with running(binary, "100", "60000") as server:
        with connect(server.port) as client:
            client.sendall(ask("/count?n=60"))
            assert client.recv(1000).startswith(b"HTTP/1.1 200 ")
            started = time.monotonic()
            server.process.send_signal(signal.SIGTERM)
            assert read_all(client).endswith(b"0\r\n\r\n")
            # The connection does not wait for another request until the limit.
            assert time.monotonic() - started < 2
        server.output, server.errors = server.process.communicate(timeout=20)
        server.status = server.process.returncode


def test_the_memory_of_a_client_that_waits(tmp_path: Path) -> None:
    def memory(clients: int) -> int:
        start = server.memory()
        waiting = []
        for _ in range(clients):
            waiting.append(connect(server.port))
            waiting[-1].sendall(b"POST / HTTP/1.1\r\nHost: h\r\nContent-Length: 60000\r\n\r\n" + b"x" * 60000)
            assert waiting[-1].recv(1000).endswith(b"60000")
        found = server.memory() - start
        for client in waiting:
            client.close()
        return found // clients

    # ASan keeps memory that is free.
    with running(build(tmp_path, PROGRAM, asan=False), "1000", "60000") as server:
        # Without the bytes of the last request, which were 60 KB more
        assert memory(300) < 60


def test_the_limit_for_the_last_answers(binary: Path) -> None:
    with running(binary, "100", "60000") as server:
        with connect(server.port) as client:
            client.sendall(ask("/slow?s=60"))
            time.sleep(0.3)
            started = time.monotonic()
            server.stop()
            assert 2 < time.monotonic() - started < 10
            assert read_all(client) == b""
    assert server.output == "saved\n"


def test_lost_connections(binary: Path) -> None:
    with running(binary, "100", "300") as server:
        for number in range(60):
            client = connect(server.port)
            client.sendall(ask(("/slow", "/endless", "/count")[number % 3]))
            if number % 2:
                client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\0\0\0\0\0\0\0")
            client.close()
        assert talk(server.port, GET).startswith(b"HTTP/1.1 200 ")
    assert server.errors == ""
