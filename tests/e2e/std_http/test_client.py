"""The client of std.network.http against servers that write plain bytes, right and wrong ones.

Coverage program: docs/examples/04-expert/21m-http.sl.
"""

from __future__ import annotations

import gzip
import os
import socket
import ssl
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tests.e2e.native_harness import ASAN_OPTIONS, E2E_SKIP
from tests.e2e.std_http.server_process import build

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# The first argument names what to do, the second one is the base of the URLs, and the third one is another server.
PROGRAM = """import std.system.env as env
import std.network.http as http
import std.files.io as io
import std.chrono.time as time
from std.network.http import Client, HttpError, Response
from std.formats.json import FromJson
from std.formats.url import Url

@derive(FromJson)
record User:
    name: string

fn shown(answer: Result[Response, HttpError]) -> string:
    return match answer:
        Ok(found) => `{found.status} {found.url}`
        Err(error) => `{error.reason}: {error.message}`

fn text_of(body: Result[string, HttpError]) -> string:
    return match body:
        Ok(text) => text
        Err(error) => `{error.reason}: {error.message}`

async fn show(url: string) -> None:
    let answer = await http.get(url, timeout=time.seconds(30))
    match answer:
        Ok(found) => print(`{found.status} {text_of(await found.text())}`)
        Err(_) => print(shown(answer))

async fn send(base: string) -> Result[None, Error]:
    let _ = try await http.get(`{base}/a?x=1`, query={'y': 'a b&'})
    let _ = try await http.post(`{base}/a`, json={'name': 'Ana', 'age': 41})
    let _ = try await http.put(`{base}/a`, form={'q': 'a b', 'é': '1'})
    let _ = try await http.patch(`{base}/a`, text='é', headers={'Content-Type': 'text/x', 'X-A': 'b', 'User-Agent': 'me'})
    let _ = try await http.post(`{base}/a`, body=[byte(0), byte(255)])
    let _ = try await http.post(base)
    let _ = try await http.delete(`{base}//two`)
    let _ = try await http.request('PURGE', base.replace('//', '//ana:p%40ss@'))
    let head = try await http.head(base)
    print(head.headers.get('Content-Length'))
    print(text_of(await head.text()))
    let user = try await (try await http.get(`{base}/user`)).json_as[User]()
    print(user.name)
    print(shown(await http.get(`{base}/a`, headers={'x': 'a\\r\\nb: c'})))
    print(shown(await http.get(`{base}/a`, headers={'x\\r\\nb': 'c'})))
    print(shown(await http.request('GET / HTTP/1.1\\r\\nx: y', base)))
    print(shown(await http.post(`{base}/a`, text='a', body=[])))
    for url in ['', 'users', 'ftp://h/', 'http://h/a b', 'http://h/\\r\\nx: y', 'http://h\\r\\n/']:
        print(shown(await http.get(url)))
    return Ok(None)

async fn follow(base: string, other: string) -> Result[None, Error]:
    let secrets = {'Authorization': 'token', 'Cookie': 'a=b', 'Host': 'mine', 'X-A': 'c'}
    for path in ['/same', '/other', '/301', '/303', '/307', '/loop', '/long', '/ftp', '/bad', '/nowhere']:
        let answer = await http.post(`{base}{path}`, text='hello', headers=secrets, redirects=3)
        print(`{path} {shown(answer)}`)
    print(shown(await http.get(`{base}/same`, redirects=0)))
    print(shown(await http.get(`{base}/same`, redirects=1)))
    # What all requests of a client share is for its own server.
    let api = Client(base=`{base}/v1/`, headers={'Authorization': 'token', 'X-A': 'c'})
    for url in ['users?a=1', '/top', `{other}/away`]:
        print(shown(await api.get(url)))
    print(shown(await api.get(`{other}/given`, headers={'authorization': 'mine'})))
    return Ok(None)

async fn keep(base: string) -> Result[None, Error]:
    let api = Client(base=base)
    for path in ['/a', '/a', '/chunks', '/a', '/closing', '/a', '/then-closed', '/a', '/noisy', '/a', '/unread', '/a']:
        let answer = try await api.get(path)
        if path != '/unread':
            print(`{path} {try await answer.text()}`)
        await time.sleep(time.milliseconds(50))
    let first = spawn(api.get('/a'))
    let second = spawn(api.get('/a'))
    print(try await (try await first).text())
    print(try await (try await second).text())
    return Ok(None)

async fn repeat(base: string) -> Result[None, Error]:
    let api = Client(base=base)
    print(try await (try await api.get('/one')).text())
    print(shown(await api.get('/lost')))
    print(try await (try await api.get('/one')).text())
    print(shown(await api.post('/lost')))
    return Ok(None)

async fn cuts(base: string, count: int64) -> Result[None, Error]:
    for at in 0..count:
        for way in ['pause', 'end']:
            let answer = await http.get(`{base}/{way}/{at}`)
            let found = match answer:
                Ok(good) => text_of(await good.text())
                Err(error) => `{error.reason}`
            print(`{way} {at} {found}`)
    return Ok(None)

# Each server has its own address.
async fn many(port: string) -> Result[None, Error]:
    let api = Client()
    for number in 1..251:
        let _ = try await (try await api.get(`http://127.0.0.{number}:{port}/`)).text()
    let _ = await io.read_line()
    return Ok(None)

async fn limits(base: string) -> Result[None, Error]:
    let started = time.monotonic()
    print(shown(await http.get(`{base}/silent`, timeout=time.milliseconds(300))))
    let slow = try await http.get(`{base}/trickle`, timeout=time.milliseconds(600))
    print(text_of(await slow.text()))
    print(started.elapsed() < time.seconds(4))
    let long = try await http.get(`{base}/length`)
    print(match await long.bytes(limit=10):
        Ok(_) => 'read'
        Err(error) => `{error.reason}`
    )
    let endless = try await http.get(`{base}/endless`)
    print(match await endless.bytes(limit=100000):
        Ok(_) => 'read'
        Err(error) => `{error.reason}`
    )
    # Nobody waits for this one any more.
    let lost = spawn(http.get(`{base}/silent`))
    await time.sleep(time.milliseconds(100))
    cancel(lost)
    return Ok(None)

async fn pieces(base: string) -> Result[None, Error]:
    let answer = try await http.get(base)
    let total: int64 = 0
    let largest: int64 = 0
    loop:
        let piece = try await answer.read()
        if piece is None:
            break
        total += (piece ?? []).len()
        largest := max(largest, (piece ?? []).len())
    print(total)
    print(largest)
    return Ok(None)

async fn main() -> Result[None, Error]:
    let what = env.args().get(0)
    let base = env.args().get(1)
    let other = env.args().get(2)
    if what == 'send':
        try await send(base)
    if what == 'follow':
        try await follow(base, other)
    if what == 'keep':
        try await keep(base)
    if what == 'repeat':
        try await repeat(base)
    if what == 'many':
        try await many(other)
    if what == 'cuts':
        try await cuts(base, int64(other))
    if what == 'limits':
        try await limits(base)
    if what == 'pieces':
        try await pieces(base)
    if what == 'show':
        for url in env.args():
            if url.starts_with('http'):
                await show(url)
    return Ok(None)
"""


@pytest.fixture(scope="module")
def binary(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build(tmp_path_factory.mktemp("client"), PROGRAM)


@dataclass
class Peer:
    """A server that gives each connection to a function, and remembers the requests."""

    base: str = ""
    requests: list[str] = field(default_factory=list)
    connections: int = 0


def read_request(client: socket.socket) -> str:
    """The head and the body of the next request, or nothing at the end."""
    data = b""
    while b"\r\n\r\n" not in data:
        piece = client.recv(1)
        if not piece:
            return ""
        data += piece
    for line in data.split(b"\r\n"):
        if line.startswith(b"content-length: "):
            left = int(line[16:])
            while left > 0 and (piece := client.recv(left)):
                data += piece
                left -= len(piece)
    return data.decode("latin-1")


@contextmanager
def serving(
    answer: Callable[[str, socket.socket], object], tls: ssl.SSLContext | None = None, host: str = "127.0.0.1"
) -> Iterator[Peer]:
    """`answer` gets the target of a request, and gives the bytes to send, or something false to end the connection."""
    peer = Peer()
    listener = socket.create_server((host, 0))
    peer.base = f"{'https' if tls else 'http'}://127.0.0.1:{listener.getsockname()[1]}"

    def work(client: socket.socket) -> None:
        with client:
            client.settimeout(20)
            client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            try:
                if tls:
                    client = tls.wrap_socket(client, server_side=True)
                while request := read_request(client):
                    peer.requests.append(request)
                    found = answer(request.split(" ")[1], client)
                    if not found:
                        return
                    assert isinstance(found, bytes)
                    client.sendall(found)
            except OSError:
                pass

    def accept() -> None:
        while True:
            try:
                client, _ = listener.accept()
            except OSError:
                return
            peer.connections += 1
            threading.Thread(target=work, args=(client,), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    try:
        yield peer
    finally:
        listener.shutdown(socket.SHUT_RDWR)
        listener.close()


def ask(binary: Path, *arguments: str) -> list[str]:
    found = subprocess.run(
        [str(binary), *arguments, ""][:4] if len(arguments) < 3 else [str(binary), *arguments],
        capture_output=True,
        text=True,
        timeout=60,
        env=os.environ | {"ASAN_OPTIONS": ASAN_OPTIONS},
    )
    assert (found.returncode, found.stderr) == (0, ""), found.stdout + found.stderr
    return found.stdout.splitlines()


def whole(text: str, *headers: str, status: int = 200) -> bytes:
    head = [f"HTTP/1.1 {status} Whatever", *headers, f"Content-Length: {len(text)}", "", text]
    return "\r\n".join(head).encode()


def test_what_goes_out(binary: Path) -> None:
    with serving(lambda target, _: whole('{"name": "Ana"}')) as peer:
        lines = ask(binary, "send", peer.base)
    host = peer.base.removeprefix("http://")
    start = f"host: {host}\r\nuser-agent: sigil\r\naccept: */*\r\naccept-encoding: gzip\r\n"
    assert peer.requests[:9] == [
        f"GET /a?x=1&y=a%20b%26 HTTP/1.1\r\n{start}\r\n",
        f"POST /a HTTP/1.1\r\n{start}content-type: application/json\r\ncontent-length: 23\r\n\r\n"
        '{"name":"Ana","age":41}',
        f"PUT /a HTTP/1.1\r\n{start}content-type: application/x-www-form-urlencoded\r\ncontent-length: 16\r\n\r\n"
        "q=a%20b&%C3%A9=1",
        f"PATCH /a HTTP/1.1\r\nhost: {host}\r\naccept: */*\r\naccept-encoding: gzip\r\ncontent-type: text/x\r\nx-a: b\r\nuser-agent: me\r\n"
        "content-length: 2\r\n\r\nÃ©",
        f"POST /a HTTP/1.1\r\n{start}content-type: application/octet-stream\r\ncontent-length: 2\r\n\r\n\0ÿ",
        f"POST / HTTP/1.1\r\n{start}content-length: 0\r\n\r\n",
        f"DELETE //two HTTP/1.1\r\n{start}\r\n",
        f"PURGE / HTTP/1.1\r\n{start}authorization: Basic YW5hOnBAc3M=\r\n\r\n",
        f"HEAD / HTTP/1.1\r\n{start}\r\n",
    ]
    # The wrong ones do not reach a server.
    assert len(peer.requests) == 10
    assert lines[:3] == ["15", "", "Ana"]
    assert [line.split(":")[0] for line in lines[3:]] == ["InvalidArgument"] * 4 + ["BadUrl"] * 6


def test_redirects(binary: Path) -> None:
    with serving(lambda target, _: whole("there")) as other:
        places = {
            "/same": (302, "end"),
            "/other": (307, f"{other.base}/end"),
            "/301": (301, "/end"),
            "/303": (303, "/end"),
            "/307": (307, "/end"),
            "/loop": (302, "/loop"),
            "/long": (302, "/same"),
            "/ftp": (302, "ftp://h/"),
            "/bad": (302, "http://[/"),
        }

        def answer(target: str, _: socket.socket) -> bytes:
            if target in places:
                return whole("moved", f"Location: {places[target][1]}", status=places[target][0])
            return whole("", status=302) if target == "/nowhere" else whole("end")

        with serving(answer) as peer:
            lines = ask(binary, "follow", peer.base, other.base)
    base = peer.base
    assert lines[:10] == [
        f"/same 200 {base}/end",
        f"/other 200 {other.base}/end",
        f"/301 200 {base}/end",
        f"/303 200 {base}/end",
        f"/307 200 {base}/end",
        "/loop TooManyRedirects: more than 3 redirects",
        f"/long 200 {base}/end",
        "/ftp BadUrl: expected a URL that starts with http:// or https:// and not 'ftp'",
        "/bad BadMessage: a redirect to a wrong URL: expected an IPv6 address in brackets at position 7",
        f"/nowhere 302 {base}/nowhere",
    ]
    assert lines[10:12] == [f"302 {base}/same", f"200 {base}/end"]
    # A redirect to another server keeps the body, but no secret, and not the name of the first one.
    away = other.requests[0]
    assert away.startswith("POST /end ") and away.endswith("hello") and "x-a: c" in away
    assert "token" not in away and "cookie" not in away
    assert f"host: {other.base.removeprefix('http://')}\r\n" in away and "host: mine" in peer.requests[0]
    ends = [request for request in peer.requests if " /end " in request]
    assert [request.split(" ")[0] for request in ends[:4]] == ["GET", "GET", "GET", "POST"]
    assert all("authorization: token" in request and "cookie: a=b" in request for request in ends[:4])
    assert "content-type" not in ends[0] and "content-length" not in ends[0] and ends[3].endswith("hello")
    assert [request.split(" ")[1] for request in peer.requests[-2:]] == ["/v1/users?a=1", "/top"]
    assert all("authorization: token" in request for request in peer.requests[-2:])
    assert "token" not in other.requests[1] and "x-a: c" in other.requests[1]
    assert "authorization: mine" in other.requests[2]


def test_a_client_keeps_its_connections(binary: Path) -> None:
    def answer(target: str, client: socket.socket) -> bytes:
        if target == "/chunks":
            return b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nok\r\n0\r\n\r\n"
        if target == "/closing":
            client.sendall(whole("ok", "Connection: close"))
            return b""
        if target == "/then-closed":
            client.sendall(whole("ok"))
            return b""
        # More than was asked for: it must not become the answer of the next request.
        return whole("ok") + (whole("wrong") if target == "/noisy" else b"")

    with serving(answer) as peer:
        lines = ask(binary, "keep", peer.base)
    assert all(line.endswith("ok") for line in lines)
    # A new one after each of the three that ended or said too much, after the unread one, and for the second at a time
    assert peer.connections == 6


def test_a_connection_that_ends_when_it_is_used_again(binary: Path) -> None:
    lost: list[str] = []

    def answer(target: str, _: socket.socket) -> bytes:
        if target == "/lost" and peer.requests[-1] not in lost:
            lost.append(peer.requests[-1])
            return b""
        return whole("ok")

    with serving(answer) as peer:
        lines = ask(binary, "repeat", peer.base)
    assert lines == ["ok", f"200 {peer.base}/lost", "ok", "Connection: the connection ended in the middle of a message"]
    assert [request.split(" ")[0] for request in peer.requests] == ["GET", "GET", "GET", "GET", "POST"]


def test_a_client_of_many_servers(binary: Path) -> None:
    def answer(target: str, client: socket.socket) -> bytes:
        client.sendall(whole("ok"))
        time.sleep(0.1)
        return b""

    with serving(answer, host="0.0.0.0") as peer:
        command = [str(binary), "many", peer.base, peer.base.rsplit(":")[-1]]
        pipe = subprocess.PIPE
        with subprocess.Popen(command, stdin=pipe, stdout=pipe, stderr=pipe, text=True) as program:
            while peer.connections < 250 and program.poll() is None:
                time.sleep(0.05)
            # It drops those that their server has closed, now and then.
            assert len(os.listdir(f"/proc/{program.pid}/fd")) < 200
            assert program.communicate("\n", timeout=20) == ("", "") and program.returncode == 0


@pytest.mark.parametrize(
    "message",
    [
        b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\nabcd",
        b"HTTP/1.1 103 Early\r\nX: y\r\n\r\nHTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n1\r\nd\r\n0\r\nX: y\r\n\r\n",
    ],
)
def test_an_answer_cut_at_each_byte(binary: Path, message: bytes) -> None:
    def answer(target: str, client: socket.socket) -> bytes:
        _, way, at = target.split("/")
        client.sendall(message[: int(at)])
        if way == "end":
            return b""
        time.sleep(0.002)
        client.sendall(message[int(at) :])
        return b""

    with serving(answer) as peer:
        lines = ask(binary, "cuts", peer.base, str(len(message)))
    assert len(lines) == 2 * len(message)
    for line in lines:
        way, _, found = line.split(" ", 2)
        # An answer that ends too soon is an error, and never a shorter text.
        assert found == "abcd" if way == "pause" else found.startswith("Connection"), line


WRONG = {
    "no HTTP": b"SSH-2.0-x\r\n\r\n",
    "another version": b"HTTP/2 200\r\n\r\n",
    "no status": b"HTTP/1.1\r\n\r\n",
    "a wrong status": b"HTTP/1.1 2x0 OK\r\n\r\n",
    "another protocol": b"HTTP/1.1 101 Switching\r\n\r\n",
    "two lengths": b"HTTP/1.1 200 OK\r\nContent-Length: 1\r\nContent-Length: 2\r\n\r\nab",
    "length and chunks": b"HTTP/1.1 200 OK\r\nContent-Length: 1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
    "a folded line": b"HTTP/1.1 200 OK\r\nX: a\r\n b\r\n\r\n",
    "a line without CR": b"HTTP/1.1 200 OK\n\r\n",
    "a wrong chunk": b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\n",
}


def test_answers_that_are_wrong(binary: Path) -> None:
    messages = [*WRONG.values(), b"HTTP/1.1 200 OK\r\nX: " + b"a" * 70_000, b"HTTP/1.0 200 OK\r\n\r\nto the end"]

    def answer(target: str, client: socket.socket) -> bytes:
        client.sendall(messages[int(target[1:])])
        return b""

    with serving(answer) as peer:
        lines = ask(binary, "show", *(f"{peer.base}/{number}" for number in range(len(messages))))
    assert len(lines) == len(messages)
    for name, line in zip(WRONG, lines, strict=False):
        assert "BadMessage: " in line, name
    assert lines[-2].startswith("TooLarge: ")
    assert lines[-1] == "200 to the end"


def test_answers_in_gzip(binary: Path) -> None:
    text = gzip.compress(b"a long text " * 1000)
    coded = b"Content-Encoding: GZIP\r\n"
    chunks = b"".join(b"1\r\n%c\r\n" % byte for byte in text)
    messages = [
        b"Content-Length: %d\r\n" % len(text) + coded + b"\r\n" + text,
        b"Transfer-Encoding: chunked\r\n" + coded + b"\r\n" + chunks + b"0\r\n\r\n",
        b"Content-Length: 0\r\n" + coded + b"\r\n",
        b"Transfer-Encoding: chunked\r\n" + coded + b"\r\n0\r\n\r\n",
        b"Content-Length: 20\r\n" + coded + b"\r\n" + text[:20],
        b"Content-Length: 5\r\n" + coded + b"\r\nplain",
        # 200 MB in 200 KB
        coded + b"\r\n" + gzip.compress(bytes(200_000_000), 9),
    ]

    def answer(target: str, client: socket.socket) -> bytes:
        client.sendall(b"HTTP/1.1 200 OK\r\n" + messages[int(target[1:])])
        return b""

    with serving(answer) as peer:
        lines = ask(binary, "show", *(f"{peer.base}/{number}" for number in range(len(messages))))
    assert lines[:4] == ["200 " + "a long text " * 1000] * 2 + ["200 "] * 2
    assert [line.split(":")[0] for line in lines[4:]] == ["200 BadMessage", "200 BadMessage", "200 TooLarge"]


def test_a_packed_body_becomes_plain_in_small_pieces(binary: Path) -> None:
    packed = gzip.compress(bytes(50_000_000), 9)
    head = b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: %d\r\n\r\n" % len(packed)
    with serving(lambda target, _: head + packed) as peer:
        total, largest = ask(binary, "pieces", peer.base)
    # The limit of a body counts a piece only when it is in memory. This one arrives in one read.
    assert int(total) == 50_000_000
    assert int(largest) < 5_000_000


def test_limits_of_the_client(binary: Path) -> None:
    def answer(target: str, client: socket.socket) -> bytes:
        if target == "/silent":
            time.sleep(8)
        if target == "/length":
            return whole("x" * 11)
        if target == "/trickle":
            client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n")
            for _ in range(100):
                client.sendall(b"x")
                time.sleep(0.05)
        if target == "/endless":
            client.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
            while True:
                client.sendall(b"x" * 65536)
        return b""

    with serving(answer) as peer:
        lines = ask(binary, "limits", peer.base)
    assert lines == [
        "Timeout: the other side took too long",
        "Timeout: the other side took too long",
        "true",
        "TooLarge",
        "TooLarge",
    ]


def test_a_server_of_python(binary: Path) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"from python")

        def log_message(self, *_: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert ask(binary, "show", f"http://127.0.0.1:{server.server_port}/") == ["200 from python"]
    finally:
        server.shutdown()
        server.server_close()


def test_nobody_answers(binary: Path) -> None:
    with socket.create_server(("127.0.0.1", 0)) as closed:
        port = closed.getsockname()[1]
    assert ask(binary, "show", f"http://127.0.0.1:{port}/")[0].startswith("Connection: ")
