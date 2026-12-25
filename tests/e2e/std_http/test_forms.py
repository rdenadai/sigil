"""Cookies, forms, and files in forms, against small readers in Python and the bytes of browsers.

Coverage program: docs/examples/04-expert/34-web-service/main.sl. `SIGIL_HTTP_MESSAGES=20000` makes a longer run of
the random forms, and `SIGIL_HTTP_SEED=7` another one.
"""

from __future__ import annotations

import email
import http.client
import http.server
import os
import subprocess
import threading
import urllib.parse
from collections.abc import Iterator
from http.cookies import SimpleCookie
from pathlib import Path
from random import Random

import pytest

from tests.e2e.native_harness import ASAN_OPTIONS, E2E_SKIP
from tests.e2e.std_http import random_forms
from tests.e2e.std_http.server_process import Server, build, running

pytestmark = [pytest.mark.e2e, E2E_SKIP]

COUNT = int(os.environ.get("SIGIL_HTTP_MESSAGES", "600"))
SEED = int(os.environ.get("SIGIL_HTTP_SEED", "1"))
FORM = "application/x-www-form-urlencoded"
FILES = "multipart/form-data; boundary=x"

SERVER = f"""import std.formats.encoding as encoding
import std.system.env as env
import std.network.http as http
import std.chrono.time as time
from std.network.http import HttpError, HttpReason, Request, Response, SameSite

fn hex(text: string) -> string:
    return encoding.hex(encoding.utf8(text))

# The status that the handler sees is in the log.
async fn answer(request: Request) -> Result[Response, Error]:
    let found = await find(request)
    match found:
        Ok(_) => None
        Err(error) => print(request.status_of(error))
    return found

async fn find(request: Request) -> Result[Response, Error]:
    let lines: list[string] = []
    if request.path() == '/form':
        for pair in (try await request.form(max_fields=3)).to_list():
            lines.append(`{{hex(pair.key)}}={{hex(pair.value)}}`)
    else if request.path() == '/files':
        let form = try await request.form_data(limit=5000, max_parts={random_forms.MAX_PARTS}, max_part={random_forms.MAX_PART})
        for pair in form.fields.to_list():
            lines.append(`{{hex(pair.key)}}={{hex(pair.value)}}`)
        for pair in form.files.to_list():
            lines.append(`{{hex(pair.key)}}={{hex(pair.value.name)}}={{encoding.hex(pair.value.data)}}={{pair.value.kind}}`)
    else if request.path() == '/fail':
        return Err(HttpError {{ reason: HttpReason.InvalidBody, message: 'mine' }})
    else if request.path() == '/cookies':
        for pair in iter(request.cookies()):
            lines.append(`{{pair.key}}={{pair.value}}`)
    else:
        let made = http.text('')
        let words = request.url.query
        try made.set_cookie(words.get('name', 'a'), words.get('value', '1'), path=words.get('path', '/'))
        try made.set_cookie('all', 'b', max_age=time.hours(2), secure=false, http_only=false, same_site=SameSite.Strict)
        try made.set_cookie('else', '', path='/x', same_site=SameSite.Everywhere)
        try made.delete_cookie('old', path='/x')
        if words.contains('open'):
            try made.set_cookie('open', '1', secure=false, same_site=SameSite.Everywhere)
        return Ok(made)
    return Ok(http.text('\\n'.join(lines)))

async fn main() -> Result[None, Error]:
    try await http.serve(answer, port=int32(env.args().get(0)))
    return Ok(None)
"""


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    with running(build(tmp_path_factory.mktemp("forms"), SERVER)) as found:
        yield found


def ask(port: int, path: str, body: bytes = b"", kind: str = "", **headers: str) -> tuple[int, str, list[str]]:
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        client.request("POST", path, body, headers | ({"content-type": kind} if kind else {}))
        answer = client.getresponse()
        return answer.status, answer.read().decode(), answer.headers.get_all("set-cookie", [])
    finally:
        client.close()


def unhex(text: str) -> list[tuple[str, ...]]:
    return [tuple(bytes.fromhex(word).decode() for word in line.split("=")) for line in text.split("\n") if line]


def test_the_cookies_of_a_request(server: Server) -> None:
    given = 'a=1; b=x=y;c = " q" ;; d; a=2; e='
    assert ask(server.port, "/cookies", cookie=given)[1].split("\n") == ["a=1", "b=x=y", 'c=" q"', "e="]
    assert ask(server.port, "/cookies")[1] == ""


def test_the_cookies_of_an_answer(server: Server) -> None:
    status, _, lines = ask(server.port, "/set?name=sid&value=a/b%3Dc")
    assert status == 200
    assert lines == [
        "sid=a/b=c; Path=/; Secure; HttpOnly; SameSite=Lax",
        "all=b; Path=/; Max-Age=7200; SameSite=Strict",
        "else=; Path=/x; Secure; HttpOnly; SameSite=None",
        "old=; Path=/x; Max-Age=0; Secure; HttpOnly; SameSite=Lax",
    ]
    read = SimpleCookie(lines[0])["sid"]
    assert (read.value, read["path"], read["secure"], read["samesite"]) == ("a/b=c", "/", True, "Lax")


@pytest.mark.parametrize(
    "query",
    [
        *(
            f"value={urllib.parse.quote(value)}"
            for value in ("a; Domain=x", "a\r\nx: y", "a b", 'a"', "a,b", "a\\b", "\x7f", "é")
        ),
        *(f"name={urllib.parse.quote(name)}" for name in ("", "a b", "a=b", "a;b", "a\r\n", "é")),
        *(f"path={urllib.parse.quote(path)}" for path in ("x", "/;a", "/\r\n")),
        "open=1",
    ],
)
def test_a_cookie_that_would_add_something_is_an_error(server: Server, query: str) -> None:
    assert ask(server.port, f"/set?{query}") == (500, "internal error", [])


def test_a_form(server: Server) -> None:
    sent = [("a", "1 & 2"), ("a", "é"), ("b", "")]
    body = urllib.parse.urlencode(sent).encode()
    for kind in (FORM, "Application/X-WWW-Form-Urlencoded ; charset=UTF-8"):
        status, text, _ = ask(server.port, "/form", body, kind)
        assert (status, unhex(text)) == (200, sent)


@pytest.mark.parametrize(
    ("body", "kind", "status", "why"),
    [
        (b"a=%zz", FORM, 400, "%"),
        (b"a=%ff", FORM, 400, ""),
        (b"a=\xff", FORM, 400, ""),
        (b"a=1", "", 400, "expected a body of the type application/x-www-form-urlencoded and not ''"),
        (b"a=1", "text/plain", 400, "and not 'text/plain'"),
        (b"a=1&b=2&c=3&d=4", FORM, 413, "the body is too large"),
        (b"a=" + b"x" * 10_000_000, FORM, 413, "the body is too large"),
    ],
    ids=range(7),
)
def test_a_wrong_form(server: Server, body: bytes, kind: str, status: int, why: str) -> None:
    found = ask(server.port, "/form", body, kind)
    assert found[0] == status and why in found[1], found


def test_the_forms_of_browsers(server: Server) -> None:
    boundary = "----WebKitFormBoundary7MA4YWxkTrZu0gW"
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="title"\r\n\r\nA\r\nB\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="C:\\x\\é.png"\r\n'
        f"Content-Type: image/png\r\n\r\n--{boundary[:-1]}\r\n\r\n"
        f'--{boundary}\r\nContent-Disposition: form-data; name="none"; filename=""\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n\r\n--{boundary}--\r\n"
    ).encode()
    status, text, _ = ask(server.port, "/files", body, f"multipart/form-data; boundary={boundary}")
    data = f"--{boundary[:-1]}\r\n".encode().hex()
    photo = f"{b'photo'.hex()}={'é.png'.encode().hex()}={data}=image/png"
    assert (status, text) == (200, f"{b'title'.hex()}={b'A\r\nB'.hex()}\n{photo}")


@pytest.mark.parametrize(
    ("kind", "body", "status", "why"),
    [
        ("multipart/form-data", b"--x--", 400, "the form has no boundary"),
        ("multipart/form-data; boundary=", b"----", 400, "expected"),
        ("multipart/form-data; boundary=x; boundary=y", b"--x--", 400, "expected"),
        (f"multipart/form-data; boundary={'x' * 71}", b"--" + b"x" * 71 + b"--", 400, "the form has no boundary"),
        ("multipart/mixed; boundary=x", b"--x--", 400, "expected"),
        (FILES, b"", 400, "the form does not start with its boundary"),
        (FILES, b"--x--more", 400, "the form has bytes after its end"),
        (FILES, b"--x\r\n" + b"a" * 5000, 413, "the body is too large"),
    ],
    ids=range(8),
)
def test_a_wrong_form_with_files(server: Server, kind: str, body: bytes, status: int, why: str) -> None:
    found = ask(server.port, "/files", body, kind)
    assert found[0] == status and why in found[1], found


def test_an_error_of_the_program_is_not_the_fault_of_the_client(server: Server) -> None:
    assert ask(server.port, "/fail")[:2] == (500, "internal error")


def test_random_forms_mean_the_same_to_a_strict_reader(server: Server) -> None:
    random = Random(SEED)
    client = http.client.HTTPConnection("127.0.0.1", server.port, timeout=60)
    statuses = {200: 0, 400: 0, 413: 0}
    for number in range(COUNT):
        boundary = random.choice((b"x", b"--", b"a-b_c'(", b"----9Z"))
        body = random_forms.random_form(random, boundary)
        for _ in range(random.choice((0, 1, 1, 2))):
            body = random_forms.mutated(random, body, boundary)
        try:
            parts = random_forms.meaning_of(body, boundary)
            wanted = [f"{name.encode().hex()}={data.hex()}" for name, file, data in sorted_by_name(parts, False)]
            wanted += [
                f"{name.encode().hex()}={(file or '').encode().hex()}={data.hex()}"
                for name, file, data in sorted_by_name(parts, True)
            ]
            status = 200
        except random_forms.Refused as refused:
            status, wanted = refused.args[0], []
        client.request("POST", "/files", body, {"content-type": f'multipart/form-data; boundary="{boundary.decode()}"'})
        answer = client.getresponse()
        text = answer.read().decode()
        lines = ["=".join(line.split("=", 3)[:3]) for line in text.split("\n") if line]
        assert answer.status == status, (number, boundary, body, text)
        assert status != 200 or lines == wanted, (number, boundary, body)
        statuses[status] += 1
    client.close()
    assert min(statuses.values()) > COUNT * 0.02, statuses


def sorted_by_name(parts: list[random_forms.Part], files: bool) -> list[random_forms.Part]:
    """A MultiMap keeps the values of a name together, at the place of the first one."""
    wanted = [part for part in parts if (part[1] is not None) == files]
    names = list(dict.fromkeys(name for name, _, _ in wanted))
    return sorted(wanted, key=lambda part: names.index(part[0]))


def test_the_handler_sees_the_status(tmp_path: Path) -> None:
    with running(build(tmp_path, SERVER, asan=False)) as server:
        ask(server.port, "/form", b"a=%zz", FORM)
        ask(server.port, "/form", b"a&b&c&d", FORM)
        ask(server.port, "/fail")
    assert server.output == "400\n413\n500\n"
    assert server.errors == "http: POST /fail: mine\n"


CLIENT = """import std.formats.encoding as encoding
import std.system.env as env
import std.network.http as http
import std.network.http_sync as sync
from std.network.http import FormData, Upload

async fn main() -> Result[None, Error]:
    let base = env.args().get(0)
    let data = encoding.utf8('--sigil\\r\\n\\u{0}é')
    let form = FormData(fields={'title': 'one\\r\\ntwo', 'a "b" \\\\': 'é'}, files={'photo': Upload('/home/ana/x"é.PNG', data)})
    form.files.add('photo', Upload('', []))
    form.files.add('photo', Upload('b', data, kind='text/x-own'))
    print((try await http.post(base, form=form)).status)
    match await http.post(base, form=FormData(fields={'a\\r\\nb: c': ''})):
        Ok(_) => print('?')
        Err(error) => print(error.message)
    match await http.post(base, form=FormData(files={'a': Upload('x', [], kind='a\\r\\nb: c')})):
        Ok(_) => print('?')
        Err(error) => print(error.message)
    return Ok(None)
"""


def test_the_client_sends_files(tmp_path: Path) -> None:
    received: list[tuple[str, bytes]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["content-length"]))
            received.append((self.headers["content-type"], body))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *arguments: object) -> None:
            pass

    binary = build(tmp_path, CLIENT)
    with http.server.HTTPServer(("127.0.0.1", 0), Handler) as other:
        thread = threading.Thread(target=other.serve_forever)
        thread.start()
        try:
            result = subprocess.run(
                [str(binary), f"http://127.0.0.1:{other.server_port}/"],
                env=os.environ | {"ASAN_OPTIONS": ASAN_OPTIONS},
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        finally:
            other.shutdown()
            thread.join()
    refused = "the header '{}' has a line end or another control character\n"
    assert result.stdout == "204\n" + refused.format("content-disposition") + refused.format("content-type")
    assert (result.returncode, result.stderr) == (0, "")
    kind, body = received[0]
    message = email.message_from_bytes(b"content-type: " + kind.encode() + b"\r\n\r\n" + body)
    parts = message.get_payload()
    assert isinstance(parts, list) and len(received) == 1
    found = [
        (part.get_param("name", header="content-disposition"), part.get_content_type(), part.get_payload(decode=True))
        for part in parts
    ]
    data = b"--sigil\r\n\0\xc3\xa9"
    assert found == [
        ("title", "text/plain", b"one\r\ntwo"),
        ('a "b" \\', "text/plain", "é".encode()),
        ("photo", "image/png", data),
        ("photo", "application/octet-stream", b""),
        ("photo", "text/x-own", data),
    ]
    assert b'filename="x\\"\xc3\xa9.PNG"' in body and b"/home" not in body


WITHOUT_ASYNC = """import std.formats.encoding as encoding
import std.system.env as env
import std.network.http_sync as http
from std.network.http_sync import FormData, Request, Response, Upload

fn answer(request: Request) -> Result[Response, Error]:
    let found = find(request)
    match found:
        Ok(_) => None
        Err(error) => print(request.status_of(error))
    return found

fn find(request: Request) -> Result[Response, Error]:
    if request.path() == '/form':
        let made = http.text((try request.form()).get('a', '?'))
        try made.set_cookie('seen', request.cookies().get('seen', 'no'))
        return Ok(made)
    let form = try request.form_data()
    let file = form.files.get('f', Upload('?', []))
    let name = `{file.name} {encoding.from_utf8_lossy(file.data)}`
    return Ok(http.text(`{form.fields.get('a', '?')} {name}`))

fn main() -> Result[None, Error]:
    let words = env.args()
    if words.len() == 1:
        try http.serve(answer, port=int32(words.get(0)))
        return Ok(None)
    let api = http.Client(base=words.get(0))
    let first = try api.post('form', form={'a': 'x y'}, headers={'cookie': 'seen=yes'})
    print(`{try first.text()} {first.cookies().get('seen', '?')}`)
    let form = FormData(fields={'a': 'b'}, files={'f': Upload('n', encoding.utf8('data'))})
    print(try (try api.post('files', form=form)).text())
    print(try (try api.post('files', form={'a': 'b'})).text())
    return Ok(None)
"""


def test_the_same_without_async(tmp_path: Path) -> None:
    binary = build(tmp_path, WITHOUT_ASYNC)
    with running(binary) as server:
        result = subprocess.run(
            [str(binary), f"http://127.0.0.1:{server.port}/", "talk"],
            env=os.environ | {"ASAN_OPTIONS": ASAN_OPTIONS},
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    why = f"expected a body of the type multipart/form-data and not '{FORM}'"
    assert (result.returncode, result.stdout, result.stderr) == (0, f"x y yes\nb n data\n{why}\n", "")
    assert server.output == "400\n"
