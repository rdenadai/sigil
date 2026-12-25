"""https in std.network.http and std.network.http_sync, against Python and the openssl command.

Coverage programs: docs/examples/04-expert/21m-http.sl and docs/examples/04-expert/21l-tls.sl.
"""

from __future__ import annotations

import http.client
import os
import queue
import re
import socket
import ssl
import subprocess
import threading
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import ASAN_OPTIONS, E2E_SKIP
from tests.e2e.net.certificates import Authority, server_context
from tests.e2e.std_http.server_process import build, connect, free_port, read_all, running, talk
from tests.e2e.std_http.test_client import serving

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# With a certificate and a key, the server. Otherwise the client: what to do, the file of trust, and the URLs.
PROGRAM = """import std.system.env as env
import std.network.http as http
import std.network.http_sync as sync
import std.chrono.time as time
from std.network.http import Client, HttpError, Request, Response

fn shown(answer: Result[Response, HttpError]) -> string:
    return match answer:
        Ok(found) => `{found.status}`
        Err(error) => `{error.reason}: {error.message}`

async fn text_of(answer: Response) -> string:
    return match await answer.text():
        Ok(text) => text
        Err(error) => `{error.reason}: {error.message}`

async fn answer(request: Request) -> Result[Response, Error]:
    if request.method == 'POST':
        return Ok(http.bytes(try await request.bytes()))
    return Ok(http.text(`{request.path()} {request.url}`))

fn answer_sync(request: sync.Request) -> Result[sync.Response, Error]:
    return Ok(sync.text(`sync {request.path()}`))

async fn one(url: string, trust: string) -> None:
    match await http.get(url, trust=trust, headers={'authorization': 'token'}, timeout=time.seconds(10)):
        Ok(found) => print(`{found.status} {await text_of(found)}`)
        Err(error) => print(`{error.reason}: {error.message}`)

async fn keep(url: string, trust: string) -> Result[None, Error]:
    let api = Client(base=url, trust=trust)
    for path in ['/a', '/b', '/c']:
        print(try await (try await api.get(path, timeout=time.seconds(10))).text())
        await time.sleep(time.milliseconds(300))
    return Ok(None)

async fn talk(what: string, trust: string) -> Result[None, Error]:
    if what == 'keep':
        return await keep(env.args().get(2), trust)
    for at in 2..env.args().len():
        await one(env.args().get(at), trust)
    return Ok(None)

async fn serve(port: int32, certificate: string, key: string) -> Result[None, HttpError]:
    return await http.serve(answer, port=port, certificate=certificate, key=key, read_timeout=time.seconds(5))

async fn main() -> Result[None, Error]:
    let first = env.args().get(0)
    if first == 'show' or first == 'keep':
        return await talk(first, env.args().get(1))
    try await serve(int32(first), env.args().get(1), env.args().get(2))
    return Ok(None)
"""

# A request with a base in its arguments, and a server without one
SYNC = """import std.system.env as env
import std.network.http_sync as http

fn answer(request: http.Request) -> Result[http.Response, Error]:
    return Ok(http.text(`sync {request.path()}`))

fn main() -> Result[None, Error]:
    let args = env.args()
    if args.get(0) == 'get':
        print(try (try http.get(args.get(2), trust=args.get(1))).text())
        let api = http.Client(base=args.get(2), trust=args.get(1))
        print(try (try api.get('/again')).text())
        return Ok(None)
    try http.serve(answer, port=int32(args.get(0)), certificate=args.get(1), key=args.get(2))
    return Ok(None)
"""


@pytest.fixture(scope="module")
def binary(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build(tmp_path_factory.mktemp("https"), PROGRAM)


@pytest.fixture(scope="module")
def authority(tmp_path_factory: pytest.TempPathFactory) -> Authority:
    authority = Authority(tmp_path_factory.mktemp("authority"))
    authority.issue("good", "DNS:localhost,IP:127.0.0.1")
    authority.issue("other", "DNS:example.com")
    return authority


def files(authority: Authority, name: str = "good") -> tuple[Path, Path]:
    return authority.folder / f"{name}.pem", authority.folder / f"{name}.key"


def start(binary: Path, *arguments: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(binary), *map(str, arguments)],
        capture_output=True,
        text=True,
        timeout=60,
        env=os.environ | {"ASAN_OPTIONS": ASAN_OPTIONS},
    )


def ask(binary: Path, *arguments: object) -> list[str]:
    found = start(binary, *arguments)
    assert (found.returncode, found.stderr) == (0, ""), found.stdout + found.stderr
    return found.stdout.splitlines()


def whole(text: str, *headers: str, status: int = 200) -> bytes:
    return "\r\n".join([f"HTTP/1.1 {status} x", *headers, f"Content-Length: {len(text)}", "", text]).encode()


def test_a_client_checks_who_answers(binary: Path, authority: Authority) -> None:
    with serving(lambda *_: whole("hello"), server_context(files(authority))) as good:
        assert ask(binary, "show", authority.trust, good.base) == ["200 hello"]
        # Nobody that the system trusts has signed it.
        [line] = ask(binary, "show", "", good.base)
        assert re.fullmatch(r"Connection: .*comes from nobody that this program trusts", line)
        [line] = ask(binary, "show", authority.folder / "missing.pem", good.base)
        assert line.startswith("Connection: ") and "no such file" in line
        assert len(good.requests) == 1
    with serving(lambda *_: whole("hello"), server_context(files(authority, "other"))) as other:
        [line] = ask(binary, "show", authority.trust, other.base)
        assert line.startswith("Connection: ") and "is for another name" in line
        assert other.requests == []


def test_a_redirect_does_not_leave_tls(binary: Path, authority: Authority) -> None:
    """Somebody on the way could read the next request, or answer it."""
    with serving(lambda *_: whole("open")) as plain:
        with serving(
            lambda *_: whole("", f"Location: {plain.base}/end", status=302), server_context(files(authority))
        ) as safe:
            assert ask(binary, "show", authority.trust, safe.base) == [
                "BadUrl: a redirect from https to a connection that is not safe"
            ]
        assert plain.connections == 0
    # The other direction is good, but another port is another server, which does not get the secrets.
    with serving(lambda *_: whole("safe"), server_context(files(authority))) as safe:
        with serving(lambda *_: whole("", f"Location: {safe.base}/end", status=302)) as plain:
            assert ask(binary, "show", authority.trust, plain.base) == ["200 safe"]
        assert "authorization: token" in plain.requests[0]
        assert "authorization" not in safe.requests[0] and safe.requests[0].startswith("GET /end ")


def test_an_answer_that_somebody_cut(binary: Path, authority: Authority) -> None:
    """Without a length, only the goodbye of TLS says that the body is whole."""
    start = b"HTTP/1.1 200 OK\r\n\r\nhalf"

    def answer(target: str, client: socket.socket) -> bytes:
        assert isinstance(client, ssl.SSLSocket)
        client.sendall(start)
        if target == "/whole":
            client.unwrap()
        return b""

    with serving(answer, server_context(files(authority))) as peer:
        good, cut = ask(binary, "show", authority.trust, f"{peer.base}/whole", f"{peer.base}/cut")
    assert good == "200 half"
    assert cut.startswith("200 Connection: ") and "without the goodbye" in cut


def test_a_connection_stays_for_the_next_request(binary: Path, authority: Authority) -> None:
    for version in (ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3):
        context = server_context(files(authority))
        context.maximum_version = version
        with serving(lambda target, _: whole(target), context) as peer:
            assert ask(binary, "keep", authority.trust, peer.base) == ["/a", "/b", "/c"]
        assert peer.connections == 1


def test_messages_of_tls_between_two_requests(binary: Path, authority: Authority) -> None:
    """They reach a connection that waits, and are no answer that nobody asked for."""
    port = free_port()
    certificate, key = files(authority)
    server = subprocess.Popen(
        # One connection, and then it ends.
        ["openssl", "s_server", "-accept", str(port), "-cert", str(certificate), "-key", str(key), "-crlf"]
        + ["-naccept", "1"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    assert server.stdin and server.stdout
    lines: queue.Queue[str] = queue.Queue()
    threading.Thread(target=lambda: [lines.put(line) for line in server.stdout or ()], daemon=True).start()
    seen: list[str] = []

    def wait_for(text: str) -> None:
        while not seen or text not in seen[-1]:
            seen.append(lines.get(timeout=20))

    try:
        wait_for("ACCEPT")
        client = subprocess.Popen(
            [str(binary), "keep", str(authority.trust), f"https://localhost:{port}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=os.environ | {"ASAN_OPTIONS": ASAN_OPTIONS},
        )
        for path in "abc":
            wait_for(f"GET /{path} ")
            wait_for("accept-encoding")
            server.stdin.write("HTTP/1.1 200 OK\nContent-Length: 3\n\nx\n")
            server.stdin.flush()
            time.sleep(0.1)
            # An update of the keys, which wants one back
            server.stdin.write("K\n")
            server.stdin.flush()
        output, errors = client.communicate(timeout=30)
    finally:
        server.kill()
        server.communicate()
    assert (client.returncode, errors) == (0, ""), output + "".join(seen)


def test_a_server_with_a_certificate(binary: Path, authority: Authority) -> None:
    trusting = ssl.create_default_context(cafile=str(authority.trust))
    with running(binary, *map(str, files(authority))) as server:
        # Somebody who does not greet holds nobody.
        with connect(server.port):
            client = http.client.HTTPSConnection("localhost", server.port, context=trusting, timeout=20)
            for path in ("/a", "/b"):
                client.request("GET", path)
                assert client.getresponse().read().decode() == f"{path} https://localhost:{server.port}{path}"
            body = os.urandom(3_000_000)
            client.request("POST", "/", body)
            assert client.getresponse().read() == body
            client.close()
        assert b"HTTP/1.1" not in talk(server.port, b"GET / HTTP/1.1\r\nHost: a\r\n\r\n")
        for address, start, end in (
            (b"/last", b"HTTP/1.1 200 ", b"\r\n\r\n/last https://a/last"),
            # A user in front of the host is refused, as without TLS.
            (b"https://b@a/last", b"HTTP/1.1 400 ", b""),
        ):
            with socket.create_connection(("localhost", server.port), timeout=20) as raw:
                with trusting.wrap_socket(raw, server_hostname="localhost") as secure:
                    secure.sendall(b"GET " + address + b" HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
                    found = read_all(secure)
                    assert found.startswith(start) and found.endswith(end), found
        found = subprocess.run(
            ["curl", "-sS", "--cacert", str(authority.trust), f"https://localhost:{server.port}/curl"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert found.stdout == f"/curl https://localhost:{server.port}/curl", found.stderr


@pytest.mark.parametrize(
    ("certificate", "key", "message"),
    [
        ("missing.pem", "good.key", "no such file"),
        ("good.pem", "", "certificate"),
        ("", "good.key", "certificate"),
        ("good.pem", "other.key", "good.pem"),
    ],
)
def test_wrong_files_do_not_open_a_server(
    binary: Path, authority: Authority, certificate: str, key: str, message: str
) -> None:
    paths = [str(authority.folder / name) if name else "" for name in (certificate, key)]
    found = start(binary, free_port(), *paths)
    assert found.returncode == 1 and message in found.stderr, found.stderr


def test_without_async(tmp_path: Path, authority: Authority) -> None:
    program = build(tmp_path, SYNC, asan=False)
    with running(program, *map(str, files(authority))) as server:
        assert ask(program, "get", authority.trust, f"https://localhost:{server.port}/a") == ["sync /a", "sync /again"]


def test_a_certificate_without_its_name_is_an_error(tmp_path: Path, authority: Authority) -> None:
    """Such a program has no OpenSSL, and must not serve in the open."""
    source = """import std.system.env as env
import std.network.http as http

async fn answer(request: http.Request) -> Result[http.Response, Error]:
    return Ok(http.text('open'))

async fn main() -> Result[None, Error]:
    let args = env.args()
    try await http.serve(answer, '127.0.0.1', int32(args.get(0)), false, args.get(1), args.get(2))
    return Ok(None)
"""
    program = build(tmp_path, source, asan=False)
    found = start(program, free_port(), *files(authority))
    assert found.returncode == 1 and "name the arguments" in found.stderr, found.stderr
