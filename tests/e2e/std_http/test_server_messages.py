"""What the server of std.network.http takes, and what it refuses.

Coverage program: docs/examples/04-expert/21m-http.sl.
"""

from __future__ import annotations

import http.client
import re
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.std_http.server_process import Server, build, connect, read_all, running, talk

pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """import std.system.env as env
import std.network.http as http
from std.network.http import HttpError, Request, Response
from std.formats.json import FromJson, ToJson

@derive(FromJson, ToJson)
record User:
    name: string

async fn piece_of(request: Request) -> Result[Option[list[byte]], Error]:
    return Ok(try await request.read())

async fn answer(request: Request) -> Result[Response, Error]:
    let path = request.path()
    if path == '/show':
        let body = try await request.text()
        let lines = [request.method, request.url.path, `{request.url.query.to_list()}`, request.client.host, body]
        for header in request.headers.to_list():
            lines.append(`{header.key}={header.value}`)
        return Ok(http.text('|'.join(lines)))
    if path == '/user':
        let user = try await request.json_as[User]()
        return Ok(try http.json(user, status=201))
    if path == '/size':
        let size: int64 = 0
        loop:
            let piece = try await request.read()
            if piece is None:
                break
            size += (piece ?? []).len()
        return Ok(http.text(`{size}`))
    if path == '/echo':
        return Ok(http.stream(lambda => piece_of(request)))
    if path == '/twice':
        let first = try await request.text()
        return Ok(http.text(match await request.text():
            Ok(second) => second
            Err(error) => `{first} {error.reason}`
        ))
    if path == '/fail':
        let _ = try await request.text()
        return Err(HttpError { reason: http.HttpReason.InvalidArgument, message: 'the secret\\nis 42' })
    if path == '/caught':
        let _ = await request.json()
        return Err(HttpError { reason: http.HttpReason.InvalidArgument, message: 'later' })
    if path == '/header':
        return Ok(http.text('x', headers={'x-a': 'a\\r\\nset-cookie: b=c'}))
    if path == '/name':
        return Ok(http.text('x', headers={'x a': 'b'}))
    if path == '/status':
        return Ok(http.text('x', status=99))
    if path == '/none':
        return Ok(Response(204))
    if path == '/own':
        return Ok(http.text('own', headers={'content-type': 'text/x', 'Content-Length': '99', 'connection': 'x', 'Date': 'now'}))
    if path == '/fields':
        let found = http.text('x', headers={'X-Empty': '', 'X-Tab': 'a\\tb ', 'X-Text': 'caf\\u{e9}', 'Date': 'now'})
        found.headers.add('Set-Cookie', 'a=1')
        found.headers.add('x-empty', '')
        found.headers.add('set-cookie', 'b=2')
        return Ok(found)
    if path == '/go':
        return Ok(http.redirect('/show'))
    return Ok(http.html('<p>', status=404))

async fn main() -> Result[None, Error]:
    try await http.serve(answer, port=int32(env.args().get(0)), max_body=100000)
    print('saved')
    return Ok(None)
"""
GET = b"GET /show HTTP/1.1\r\nHost: h\r\n"
LAST = b"Connection: close\r\n\r\n"
POST = b"POST /show HTTP/1.1\r\nHost: h\r\n"


@pytest.fixture(scope="module")
def binary(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build(tmp_path_factory.mktemp("server"), PROGRAM)


@pytest.fixture(scope="module")
def server(binary: Path) -> Iterator[Server]:
    with running(binary) as found:
        yield found
    assert found.output == "saved\n"


def body(answer: bytes) -> str:
    return answer.split(b"\r\n\r\n", 1)[1].decode()


def test_a_connection_takes_many_requests(server: Server) -> None:
    client = http.client.HTTPConnection("127.0.0.1", server.port, timeout=20)
    sockets = set()
    for number in range(3):
        client.request("POST", "/user", body='{"name": "Ana"}', headers={"X-Number": str(number)})
        answer = client.getresponse()
        assert (answer.status, answer.read()) == (201, b'{"name":"Ana"}')
        assert answer.headers["content-type"] == "application/json"
        assert re.fullmatch(r"\w{3}, \d\d \w{3} \d{4} \d\d:\d\d:\d\d GMT", answer.headers["date"])
        sockets.add(client.sock.fileno())
    assert len(sockets) == 1
    client.close()


def test_the_parts_of_a_request(server: Server) -> None:
    message = (
        b"PUT /show?a=1&b=%20&a=2 HTTP/1.1\r\nHOST: h\r\nX-Name:  two words \r\nx-NAME: b\r\nContent-Length: 3\r\n"
    )
    answer = talk(server.port, message + LAST + "é!".encode())
    assert body(answer).startswith("PUT|/show|[(a, 1), (a, 2), (b,  )]|127.0.0.1|é!|host=h|x-name=two words|x-name=b|")


def test_request_target_escapes_utf8_and_preserves_existing_percent_escapes(server: Server) -> None:
    target = "GET /sh%6Fw?q=café[1] HTTP/1.1\r\nHost: localhost\r\nX-Probe~: ok\r\n".encode()
    answer = talk(server.port, target + LAST)
    assert body(answer).startswith("GET|/sh%6Fw|[(q, café[1])]|")
    assert "|x-probe~=ok|" in body(answer)


@pytest.mark.parametrize(
    ("target", "found"),
    [
        ("/show", "GET|/show|[]|"),
        ("/show?", "GET|/show|[]|"),
        ("/show?a=&b&a=2+3&c=%26", "GET|/show|[(a, ), (a, 2 3), (b, ), (c, &)]|"),
        ("/sh%6Fw?x=[1]", "GET|/sh%6Fw|[(x, [1])]|"),
        ("http://h/show?a=1", "GET|/show|[(a, 1)]|"),
        ("http://h/sh%6Fw", "GET|/sh%6Fw|[]|"),
    ],
)
def test_targets(server: Server, target: str, found: str) -> None:
    answer = talk(server.port, f"GET {target} HTTP/1.1\r\nHost: h\r\n".encode() + LAST)
    assert body(answer).startswith(found), answer


@pytest.mark.parametrize(
    "ending",
    [
        b"Content-Length: 4\r\n" + LAST + b"abcd",
        b"Transfer-Encoding: Chunked\r\n" + LAST + b"3;x=y\r\nabc\r\n1\r\nd\r\n0\r\nLate: 1\r\n\r\n",
    ],
)
def test_a_message_can_come_in_any_pieces(server: Server, ending: bytes) -> None:
    message = POST + ending
    whole = body(talk(server.port, message))
    assert "|abcd|" in whole
    for cut in range(1, len(message)):
        assert body(talk(server.port, message[:cut], message[cut:])) == whole, message[:cut]
    assert body(talk(server.port, *(message[at : at + 1] for at in range(len(message))), pause=0)) == whole


def test_requests_that_come_together(server: Server) -> None:
    first = POST + b"Content-Length: 2\r\n\r\nab"
    # Some clients send a line end too much after a body.
    answers = talk(server.port, first + b"\r\n" + first + GET + LAST)
    assert answers.count(b"HTTP/1.1 200") == 3


def test_fragmented_request_keeps_the_next_request_in_the_buffer(server: Server) -> None:
    answers = talk(server.port, POST + b"Content-Len", b"gth: 4\r\n\r\nab", b"cd" + GET + LAST)
    assert answers.count(b"HTTP/1.1 200") == 2
    assert b"POST|/show|[]|127.0.0.1|abcd|" in answers
    assert b"GET|/show|[]|127.0.0.1||" in answers


def test_a_body_that_nobody_reads(server: Server) -> None:
    unread = b"POST /none HTTP/1.1\r\nHost: h\r\nContent-Length: 60000\r\n\r\n" + b"x" * 60000
    assert talk(server.port, unread + GET + LAST).count(b"HTTP/1.1 ") == 2
    # A longer one ends the connection, and what comes behind it is no request.
    many = b"POST /none HTTP/1.1\r\nHost: h\r\nContent-Length: 70000\r\n\r\n" + b"x" * 70000
    answer = talk(server.port, many + GET + LAST)
    assert answer.count(b"HTTP/1.1 ") == 1 and b"connection: close" in answer


def test_bytes_after_the_last_request(server: Server) -> None:
    text = b"a" * 90_000
    with socket.socket() as client:
        # The end of the answer has to wait in the server.
        client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        client.settimeout(20)
        client.connect(("127.0.0.1", server.port))
        client.sendall(POST + b"Content-Length: 90000\r\n" + LAST + text + b"x" * 100_000)
        time.sleep(0.3)
        # A connection that ends with bytes that nobody read takes that end with it.
        answer = read_all(client)
    assert (
        answer.count(b"HTTP/1.1 ") == 1 and text in answer and answer.endswith(b"content-length=90000|connection=close")
    )


REFUSED = {
    "length and chunks": POST + b"Content-Length: 5\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
    "chunks and length": POST + b"Transfer-Encoding: chunked\r\nContent-Length: 5\r\n\r\n0\r\n\r\n",
    "two lengths": POST + b"Content-Length: 5\r\nContent-Length: 0\r\n\r\nabcde",
    "the same length twice": POST + b"Content-Length: 5\r\nContent-Length: 5\r\n\r\nabcde",
    "a list of lengths": POST + b"Content-Length: 5, 5\r\n\r\nabcde",
    "a sign": POST + b"Content-Length: +5\r\n\r\nabcde",
    "a negative length": POST + b"Content-Length: -5\r\n\r\nabcde",
    "a length without digits": POST + b"Content-Length:\r\n\r\nabcde",
    "a length in hexadecimal": POST + b"Content-Length: 0x5\r\n\r\nabcde",
    "a length that does not fit": POST + b"Content-Length: 18446744073709551621\r\n\r\nabcde",
    "another coding": POST + b"Transfer-Encoding: gzip, chunked\r\n\r\n0\r\n\r\n",
    "a wrong coding": POST + b"Transfer-Encoding: xchunked\r\n\r\n0\r\n\r\n",
    "a length after another space": POST + b"Content-Length:\xc2\xa05\r\n\r\nabcde",
    "a coding after another space": POST + b"Transfer-Encoding:\xe2\x80\x83chunked\r\n\r\n0\r\n\r\n",
    "two codings": POST + b"Transfer-Encoding: chunked\r\nTransfer-Encoding: identity\r\n\r\n0\r\n\r\n",
    "a coding with a control character": POST + b"Transfer-Encoding: \x0bchunked\r\n\r\n0\r\n\r\n",
    "chunks in HTTP/1.0": b"POST /show HTTP/1.0\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
    "a folded line": GET + b"X-A: a\r\n b\r\n\r\n",
    "a folded line with a tab": GET + b"X-A: a\r\n\tb\r\n\r\n",
    "a folded first header": b"GET /show HTTP/1.1\r\n Host: h\r\n\r\n",
    "a space before the colon": GET + b"Content-Length : 5\r\n\r\nabcde",
    "a header without a name": GET + b": a\r\n\r\n",
    "a header without a colon": GET + b"X-A\r\n\r\n",
    "a line without CR": GET + b"X-A: a\n\r\n",
    "a first line without CR": b"GET /show HTTP/1.1\nHost: h\r\n\r\n",
    "a CR in a line": GET + b"X-A: a\rX-B: b\r\n\r\n",
    "a NUL": GET + b"X-A: a\x00b\r\n\r\n",
    "no host": b"GET /show HTTP/1.1\r\n\r\n",
    "two hosts": GET + b"Host: i\r\n\r\n",
    "a host with a path": b"GET /show HTTP/1.1\r\nHost: h/x\r\n\r\n",
    "a host with a user": b"GET /show HTTP/1.1\r\nHost: a@h\r\n\r\n",
    "another version": b"GET /show HTTP/1.2\r\nHost: h\r\n\r\n",
    "no version": b"GET /show\r\nHost: h\r\n\r\n",
    "two spaces": b"GET  /show HTTP/1.1\r\nHost: h\r\n\r\n",
    "a wrong method": b"G(T /show HTTP/1.1\r\nHost: h\r\n\r\n",
    "no slash": b"GET show HTTP/1.1\r\nHost: h\r\n\r\n",
    "a wrong escape": b"GET /%zz HTTP/1.1\r\nHost: h\r\n\r\n",
    "a fragment": b"GET /a#b HTTP/1.1\r\nHost: h\r\n\r\n",
    "an address that is not UTF-8": b"GET /\xff HTTP/1.1\r\nHost: h\r\n\r\n",
    "an address with a user": b"GET http://a@h/show HTTP/1.1\r\nHost: h\r\n\r\n",
    "a request for a proxy": b"CONNECT h:443 HTTP/1.1\r\nHost: h\r\n\r\n",
    "TLS": bytes.fromhex("16030100f1010000ed0303") + b"\n",
}
CHUNKS = {
    "no size": b"\r\nabc\r\n0\r\n\r\n",
    "a wrong size": b"g\r\nabc\r\n0\r\n\r\n",
    "a sign": b"+3\r\nabc\r\n0\r\n\r\n",
    "a prefix": b"0x3\r\nabc\r\n0\r\n\r\n",
    "a space": b" 3\r\nabc\r\n0\r\n\r\n",
    "a size that does not fit": b"10000000000000003\r\nabc\r\n0\r\n\r\n",
    "more bytes than the size": b"3\r\nabcd\r\n0\r\n\r\n",
    "a long extension": b"3;" + b"a" * 1000 + b"\r\nabc\r\n0\r\n\r\n",
    "a size without CR": b"3\nabc\r\n0\r\n\r\n",
    "a chunk without CR": b"3\r\nabc\n0\r\n\r\n",
}


@pytest.mark.parametrize(
    "message",
    [pytest.param(value, id=name) for name, value in REFUSED.items()]
    + [
        pytest.param(POST + b"Transfer-Encoding: chunked\r\n\r\n" + value, id=f"chunks: {name}")
        for name, value in CHUNKS.items()
    ],
)
def test_what_has_two_meanings_is_refused(server: Server, message: bytes) -> None:
    answer = talk(server.port, message + GET + LAST)
    assert answer.startswith(b"HTTP/1.1 400 ") and answer.count(b"HTTP/1.1 ") == 1, answer
    assert b"connection: close" in answer


def test_limits(server: Server) -> None:
    line = b"GET /show?" + b"a" * 9000 + b" HTTP/1.1\r\nHost: h\r\n" + LAST
    header = b"X-A: " + b"a" * 5000 + b"\r\n"
    many = GET + header * 14 + LAST
    endless = GET + b"X: " + b"a" * 100000
    for message in (line, many, endless):
        assert talk(server.port, message).startswith(b"HTTP/1.1 431 ")
    # Names that share their place in a map make each one slower than the last.
    names = b"".join(b"X-%d:\r\n" % number for number in range(201))
    assert talk(server.port, GET + names + LAST).startswith(b"HTTP/1.1 431 ")
    longest = b"GET /show?" + b"a" * 8160 + b" HTTP/1.1\r\nHost: h\r\n"
    assert talk(server.port, longest + header * 12 + LAST).startswith(b"HTTP/1.1 200 ")


def test_a_body_that_is_too_long(server: Server) -> None:
    by_length = POST + b"Content-Length: 100001\r\n\r\n"
    in_chunks = POST + b"Transfer-Encoding: chunked\r\n\r\n" + b"9000\r\n" + b"x" * 0x9000 + b"\r\n"
    for message in (by_length + b"x" * 100001, in_chunks * 1 + in_chunks[len(POST) + 30 :] * 3):
        answer = talk(server.port, message)
        assert answer.startswith(b"HTTP/1.1 413 ") and answer.count(b"HTTP/1.1 ") == 1
    size = b"POST /size HTTP/1.1\r\nHost: h\r\nContent-Length: 3000000\r\n" + LAST + b"x" * 3000000
    assert body(talk(server.port, size)) == "3000000"


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        (b"{", "line 1, column 2: "),
        (b'{"nme": "Ana"}', "name: the field is missing"),
        (b'{"name": 1}', "name: expected a text but got 1"),
        (b"\xff", "expected a character at position 0"),
        (b"", "line 1, column 1: "),
    ],
)
def test_a_body_that_is_not_the_json(server: Server, text: bytes, reason: str) -> None:
    message = b"POST /user HTTP/1.1\r\nHost: h\r\nContent-Length: %d\r\n" % len(text) + LAST + text
    answer = talk(server.port, message)
    assert answer.startswith(b"HTTP/1.1 400 ") and reason in body(answer)


def test_a_body_is_read_once(server: Server) -> None:
    message = b"POST /twice HTTP/1.1\r\nHost: h\r\nContent-Length: 2\r\n" + LAST + b"ab"
    assert body(talk(server.port, message)) == "ab InvalidArgument"


def test_a_client_that_asks_first(server: Server) -> None:
    ask = b"Expect: 100-continue\r\nContent-Length: 2\r\n"
    with connect(server.port) as client:
        client.sendall(POST + ask + LAST)
        assert client.recv(100) == b"HTTP/1.1 100 Continue\r\n\r\n"
        client.sendall(b"ab")
        assert b"|ab|" in read_all(client)
    # A handler that does not want the body answers at once.
    answer = talk(server.port, b"POST /x HTTP/1.1\r\nHost: h\r\n" + ask + b"\r\n")
    assert answer.startswith(b"HTTP/1.1 404 ") and b"connection: close" in answer


def test_a_body_that_the_answer_reads(server: Server) -> None:
    ask = b"POST /echo HTTP/1.1\r\nHost: h\r\nContent-Length: 2\r\n"
    assert talk(server.port, ask + LAST + b"ab").endswith(b"\r\n\r\n02\r\nab\r\n0\r\n\r\n")
    # After the start of the answer it is too late to ask the client for the body.
    answer = talk(server.port, ask + b"Expect: 100-continue\r\n" + LAST + b"ab")
    assert answer.count(b"HTTP/1.1 ") == 1 and answer.endswith(b"\r\n\r\n02\r\nab\r\n0\r\n\r\n")


def test_answers(server: Server) -> None:
    def ask(path: str, method: str = "GET", version: str = "1.1") -> bytes:
        return talk(server.port, f"{method} {path} HTTP/{version}\r\nHost: h\r\n".encode() + LAST)

    assert ask("/show", "HEAD").endswith(b"\r\n\r\n") and re.search(rb"content-length: [1-9]", ask("/show", "HEAD"))
    assert ask("/none").startswith(b"HTTP/1.1 204 ") and b"content-length" not in ask("/none")
    own = ask("/own")
    assert b"content-type: text/x\r\ndate: now\r\ncontent-length: 3\r\nconnection: close\r\n\r\nown" in own
    assert b"HTTP/1.1 303 \r\nlocation: /show\r\n" in ask("/go")
    assert b"connection: close" in ask("/show", version="1.0")
    # As browsers send it
    assert "[(q[a], é|)]" in body(talk(server.port, "GET /show?q[a]=é| HTTP/1.1\r\nHost: h\r\n".encode() + LAST))
    assert body(ask("http://other/show")).startswith("GET|/show|")


def test_the_bytes_of_a_head(server: Server) -> None:
    """Names are in lower case, the values of a name stay together and in order, and each one has a line."""
    answer = talk(server.port, b"GET /fields HTTP/1.1\r\nHost: h\r\n" + LAST)
    assert answer == (
        b"HTTP/1.1 200 \r\nx-empty: \r\nx-empty: \r\nx-tab: a\tb \r\nx-text: caf\xc3\xa9\r\ndate: now\r\n"
        b"content-type: text/plain; charset=utf-8\r\nset-cookie: a=1\r\nset-cookie: b=2\r\n"
        b"content-length: 1\r\nconnection: close\r\n\r\nx"
    )


def test_errors_of_a_handler(binary: Path) -> None:
    with running(binary) as server:
        for path in ("/fail?token=1", "/caught", "/header", "/name", "/status"):
            answer = talk(server.port, f"POST {path} HTTP/1.1\r\nHost: h\r\n".encode() + LAST)
            assert answer.startswith(b"HTTP/1.1 500 ") and body(answer) == "internal error", answer
            assert b"set-cookie" not in answer
    assert server.errors.splitlines() == [
        "http: POST /fail: the secret is 42",
        "http: POST /caught: later",
        "http: POST /header: a wrong status or header",
        "http: POST /name: a wrong status or header",
        "http: POST /status: a wrong status or header",
    ]


def test_curl(server: Server, tmp_path: Path) -> None:
    if shutil.which("curl") is None:
        pytest.skip("curl is not installed")
    big = tmp_path / "big"
    big.write_bytes(b"x" * 2_000_000)
    base = f"http://127.0.0.1:{server.port}"
    for options in ([], ["-H", "transfer-encoding: chunked"], ["-0"]):
        command = ["curl", "-sS", "--data-binary", f"@{big}", *options, f"{base}/size", f"{base}/size"]
        found = subprocess.run(command, capture_output=True, text=True, timeout=60, check=True)
        assert found.stdout == "20000002000000"
