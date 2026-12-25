"""std.network.http_sync: the same client and server for programs without async.

Coverage program: docs/examples/04-expert/21m-http.sl.
"""

from __future__ import annotations

import http.client
import subprocess
import threading
import time
from pathlib import Path

import pytest

from tests.cli.std_modules import errors
from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.std_http.server_process import build, connect, free_port, running, talk

pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """import std.system.env as env
import std.network.http_sync as http
import std.chrono.time as time
from std.network.http_sync import Request, Response
from std.formats.json import FromJson, ToJson

@derive(FromJson, ToJson)
record User:
    name: string

let counts: list[int32] = [0, 0]

# Would find another answer in between if two of them could run at the same time
fn alone(url: string) -> Result[string, Error]:
    counts.set(0, counts.get(0) + 1)
    counts.set(1, counts.get(0) > counts.get(1) ? counts.get(0) : counts.get(1))
    let text = try (try http.get(url)).text()
    counts.set(0, counts.get(0) - 1)
    return Ok(`{counts.get(1)} {text}`)

fn answer(request: Request) -> Result[Response, Error]:
    let path = request.path()
    if path == '/user':
        return Ok(try http.json(try request.json_as[User]()))
    if path == '/via':
        return Ok(http.text(try alone(request.url.query.get('url', ''))))
    if path == '/stream':
        let left = [3]
        return Ok(http.stream(lambda => next(left)))
    if path == '/file':
        return Ok(try http.file(request.url.query.get('name', '')))
    if path == '/go':
        return Ok(http.redirect('/end'))
    return Ok(http.html(`{request.method} {path} {request.headers.get('x-a', '')} {request.client.host} {try request.text()}`))

fn next(left: list[int32]) -> Result[Option[list[byte]], Error]:
    if left.get(0) == 0:
        return Ok(None)
    left.set(0, left.get(0) - 1)
    return Ok([b'a'])

fn ask(base: string) -> Result[None, Error]:
    let found = try http.get(`{base}/a b`.replace(' ', '%20'), headers={'X-A': 'c'})
    print(`{found.status} {found.ok()} {found.headers.get('content-type')} {try found.text()}`)
    print(match found.text():
        Ok(_) => 'twice'
        Err(error) => error.message
    )
    print((try (try http.post(`{base}/user`, json={'name': 'Ana'})).json_as[User]()).name)
    let api = http.Client(base=base, headers={'x-a': 'all'})
    print((try api.post('/user', text='x')).status)
    let moved = try api.get('/go')
    print(`{moved.url.path} {try moved.text()}`)
    let pieces = try api.get('/stream')
    print(`{try pieces.read()} {try pieces.read()}`)
    print(try (try api.request('PUT', '/x', body=[b'z'])).text())
    print(match http.get('http://127.0.0.1:1/'):
        Ok(_) => 'answer'
        Err(error) => `{error.reason}`
    )
    return Ok(None)

fn main() -> Result[None, Error]:
    let first = env.args().get(0)
    if first.starts_with('http'):
        return ask(first)
    try http.serve(answer, port=int32(first), max_body=1000, read_timeout=time.seconds(2))
    print('saved')
    return Ok(None)
"""


@pytest.fixture(scope="module")
def binary(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build(tmp_path_factory.mktemp("sync"), PROGRAM)


def test_both_sides(binary: Path, tmp_path: Path) -> None:
    page = tmp_path / "a.css"
    page.write_text("p {}")
    with running(binary) as server, running(binary) as other:
        base = f"http://127.0.0.1:{server.port}"
        found = subprocess.run([binary, base], capture_output=True, text=True, timeout=60)
        assert (found.returncode, found.stderr) == (0, "")
        assert found.stdout.splitlines() == [
            "200 true text/html; charset=utf-8 GET /a b c 127.0.0.1 ",
            "the body was read before",
            "Ana",
            "400",
            "/end GET /end all 127.0.0.1 ",
            "[97, 97, 97] None",
            "PUT /x all 127.0.0.1 z",
            "Connection",
        ]
        client = http.client.HTTPConnection("127.0.0.1", server.port, timeout=30)
        client.request("GET", f"/file?name={page}")
        answer = client.getresponse()
        assert (answer.headers["content-type"], answer.read()) == ("text/css; charset=utf-8", b"p {}")
        client.request("POST", "/user", body="x" * 1001)
        assert client.getresponse().status == 413
        # A slow client keeps nobody waiting, and no answer starts in the middle of another one.
        with connect(server.port) as slow:
            slow.sendall(b"POST / HTTP/1.1\r\nHost: h\r\nContent-Length: 5\r\n\r\n")
            started = time.monotonic()
            answers: list[bytes] = []
            url = f"/via?url=http%3A//127.0.0.1%3A{other.port}/there"
            message = f"GET {url} HTTP/1.1\r\nHost: h\r\nConnection: close\r\n\r\n".encode()
            clients = [threading.Thread(target=lambda: answers.append(talk(server.port, message))) for _ in range(5)]
            for thread in clients:
                thread.start()
            for thread in clients:
                thread.join(30)
            assert len(answers) == 5 and all(b"\r\n\r\n1 GET /there " in answer for answer in answers), answers
            assert time.monotonic() - started < 1.9
    assert server.output == "saved\n" and server.errors == ""


def test_a_call_in_async_code_is_an_error(tmp_path: Path) -> None:
    source = "import std.network.http_sync as http\n\nasync fn main() -> None:\n    print(http.get('http://h/'))\n"
    assert "Blocking call in async fn would stop every Task" in errors(tmp_path, source)


def test_a_server_that_cannot_listen(binary: Path) -> None:
    port = free_port()
    with running(binary) as server:
        port = server.port
        found = subprocess.run([binary, str(port)], capture_output=True, text=True, timeout=60)
        assert found.returncode == 1 and "address already in use" in found.stderr.lower()
