"""How the server of std.network.http takes new clients: beside busy ones, up to its limit, and without a free descriptor.

Coverage program: docs/examples/04-expert/21m-http.sl.
"""

from __future__ import annotations

import os
import resource
import select
import subprocess
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import ASAN_OPTIONS, E2E_SKIP
from tests.e2e.net.certificates import Authority
from tests.e2e.std_http.server_process import build, connect, read_all, running

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# A server and its clients in one loop, so the numbers do not depend on the speed of the machine.
TOGETHER = """import std.formats.encoding as encoding
import std.system.env as env
import std.network.http as http
import std.network.net as net
from std.network.http import Request, Response
from std.network.net import NetError, TcpListener, TcpStream

const CLIENTS: int64 = 100

class Meter:
    pub answers: int32 = 0
    seen: map[int32, bool] = {}

    pub async fn answer(self, request: Request) -> Result[Response, Error]:
        if self.seen.len() < CLIENTS:
            self.answers += 1
            self.seen.set(request.client.port, true)
        return Ok(http.text('hello'))

    # Asks again and again until every client has had an answer
    pub async fn ask(self, stream: TcpStream) -> Result[None, NetError]:
        loop self.seen.len() < CLIENTS:
            try await net.write(stream, encoding.utf8('GET / HTTP/1.1\\r\\nHost: h\\r\\n\\r\\n'))
            let _ = try await net.read(stream, 1000)
        return Ok(None)

    pub async fn ask_with_tls(self, port: int32, trust: string) -> Result[None, NetError]:
        return await self.ask(try await net.connect('127.0.0.1', port, tls=true, trust=trust))

async fn busy(listener: TcpListener, trust: string) -> Result[None, Error]:
    let meter = Meter()
    let port = net.port(listener)
    let clients: list[TcpStream] = []
    if trust == '':
        for _ in 0..CLIENTS:
            clients.append(try await net.connect('127.0.0.1', port))
    let serving = spawn(http.serve_on(meter.answer, listener))
    let asking: list[Task[Result[None, NetError]]] = []
    for client in clients:
        asking.append(spawn(meter.ask(client)))
    if trust != '':
        for _ in 0..CLIENTS:
            asking.append(spawn(meter.ask_with_tls(port, trust)))
    for one in asking:
        try await one
    net.stop(listener)
    try await serving
    print(meter.answers)
    return Ok(None)

# A server that is cancelled leaves the next clients to the listener.
async fn cancelled(listener: TcpListener) -> Result[None, Error]:
    let serving = spawn(http.serve_on(Meter().answer, listener))
    let first = try await net.connect('127.0.0.1', net.port(listener))
    try await net.write(first, encoding.utf8('GET / HTTP/1.1\\r\\nHost: h\\r\\n\\r\\n'))
    let _ = try await net.read(first, 1000)
    cancel(serving)
    for _ in 0..20:
        let client = try await net.connect('127.0.0.1', net.port(listener))
        let _ = try await net.accept(listener)
        try await net.close(client)
    print('all')
    return Ok(None)

async fn main() -> Result[None, Error]:
    let words = env.args()
    if words.len() == 3:
        let secure = try await net.listen('127.0.0.1', 0, certificate=words.get(0), key=words.get(1))
        return await busy(secure, words.get(2))
    let listener = try await net.listen('127.0.0.1', 0)
    return words.len() == 1 ? await cancelled(listener) : await busy(listener, '')
"""

SERVER = """import std.system.env as env
import std.network.http as http
from std.network.http import Request, Response

async fn answer(request: Request) -> Result[Response, Error]:
    return Ok(http.text('hello'))

async fn main() -> Result[None, Error]:
    let words = env.args()
    try await http.serve(answer, port=int32(words.get(0)), max_clients=int64(words.get(1)))
    print('saved')
    return Ok(None)
"""
GET = b"GET / HTTP/1.1\r\nHost: h\r\n\r\n"
LAST = b"GET / HTTP/1.1\r\nHost: h\r\nConnection: close\r\n\r\n"


@pytest.fixture(scope="module")
def together(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build(tmp_path_factory.mktemp("together"), TOGETHER)


@pytest.fixture(scope="module")
def server_program(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build(tmp_path_factory.mktemp("accepts"), SERVER)


def run(binary: Path, *arguments: str) -> str:
    result = subprocess.run(
        [str(binary), *arguments],
        env=os.environ | {"ASAN_OPTIONS": ASAN_OPTIONS},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert (result.returncode, result.stderr) == (0, ""), result.stderr
    return result.stdout


def test_new_clients_do_not_wait_behind_busy_ones(together: Path) -> None:
    # All clients have an answer after 148 answers, or 116 with TLS. With one Task that accepts, it took 1300.
    assert int(run(together)) < 300


def test_new_clients_with_tls_do_not_wait_behind_busy_ones(together: Path, tmp_path: Path) -> None:
    authority = Authority(tmp_path)
    certificate, key = authority.issue("server", "IP:127.0.0.1")
    assert int(run(together, str(certificate), str(key), str(authority.trust))) < 300


def test_a_cancelled_server_keeps_no_client(together: Path) -> None:
    assert run(together, "cancel") == "all\n"


# With fewer places than Tasks that accept, and with more
@pytest.mark.parametrize("places", [1, 3, 20])
def test_no_more_clients_than_places(server_program: Path, places: int) -> None:
    with running(server_program, str(places)) as server:
        inside = [connect(server.port) for _ in range(places)]
        for client in inside:
            client.sendall(GET)
            assert client.recv(1000).endswith(b"hello")
        outside = [connect(server.port) for _ in range(5)]
        for client in outside:
            client.sendall(GET)
        assert select.select(outside, [], [], 0.3)[0] == []
        # Each place that becomes free goes to the client that waits longest.
        for leaving, waiting in zip([*inside, *outside], outside, strict=False):
            leaving.close()
            assert waiting.recv(1000).endswith(b"hello")
        for client in outside:
            client.close()
    assert server.output == "saved\n" and server.errors == ""


def test_a_server_without_a_free_descriptor(server_program: Path) -> None:
    def ask() -> bool:
        with connect(server.port) as client:
            try:
                client.sendall(LAST)
            except (BrokenPipeError, ConnectionResetError):
                return False
            return read_all(client).endswith(b"hello")

    with running(server_program, "1000") as server:
        hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
        resource.prlimit(server.process.pid, resource.RLIMIT_NOFILE, (40, hard))
        # Those that get no descriptor are told so by the end of the connection. The others stay.
        clients = [connect(server.port) for _ in range(60)]
        turned_away = [client for client in clients if select.select([client], [], [], 0.5)[0]]
        assert 20 < len(turned_away) < 50
        assert all(read_all(client) == b"" for client in turned_away)
        for client in clients:
            client.close()
        # The server goes on.
        end = time.monotonic() + 60
        while not ask():
            assert time.monotonic() < end
    assert "accept: too many open files" in server.errors
