"""Random and nearly right messages: std.network.http has to understand what a small strict reader understands.

Coverage program: docs/examples/04-expert/21m-http.sl. `SIGIL_HTTP_MESSAGES=20000` makes a longer run, and
`SIGIL_HTTP_SEED=7` another one.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import threading
import time
from pathlib import Path
from random import Random

import pytest

from tests.e2e.native_harness import ASAN_OPTIONS, E2E_SKIP
from tests.e2e.std_http.random_messages import (
    Meaning,
    answer_of,
    meaning_of,
    mutated,
    pieces_of,
    random_answer,
    random_request,
)
from tests.e2e.std_http.server_process import build, connect, read_all, running

pytestmark = [pytest.mark.e2e, E2E_SKIP]

COUNT = int(os.environ.get("SIGIL_HTTP_MESSAGES", "400"))
SEED = int(os.environ.get("SIGIL_HTTP_SEED", "1"))
WORKERS = 8

SERVER = """import std.formats.encoding as encoding
import std.system.env as env
import std.network.http as http
from std.network.http import Request, Response

fn hex(text: string) -> string:
    return encoding.hex(encoding.utf8(text))

async fn answer(request: Request) -> Result[Response, Error]:
    if request.url.path == '/unread':
        return Ok(http.text('unread'))
    let body = try await request.bytes()
    let lines = [request.method, `{request.url.host}:{request.url.port}`, request.url.path, encoding.hex(body)]
    for pair in request.url.query.to_list():
        lines.append(`{hex(pair.key)}?{hex(pair.value)}`)
    for header in request.headers.to_list():
        lines.append(`{header.key}={hex(header.value)}`)
    return Ok(http.text('\\n'.join(lines)))

async fn main() -> Result[None, Error]:
    try await http.serve(answer, port=int32(env.args().get(0)))
    return Ok(None)
"""

# Asks for /0, /1, and so on with one Client, so that an answer can hurt the ones after it.
CLIENT = """import std.formats.encoding as encoding
import std.system.env as env
import std.network.http as http
from std.network.http import Response

fn hex(text: string) -> string:
    return encoding.hex(encoding.utf8(text))

async fn shown(answer: Response) -> string:
    let lines: list[string] = []
    for header in answer.headers.to_list():
        lines.append(`{header.key}={hex(header.value)}`)
    let body = match await answer.bytes():
        Ok(data) => encoding.hex(data)
        Err(error) => `{error.reason}`
    return `{answer.status} {','.join(lines)} {body}`

async fn main() -> Result[None, Error]:
    let client = http.Client(base=env.args().get(0), headers={'accept-encoding': 'identity'})
    for number in 0..int32(env.args().get(1)):
        let text = match await client.request(number % 7 == 0 ? 'HEAD' : 'GET', `/{number}`, redirects=0):
            Ok(answer) => await shown(answer)
            Err(error) => `{error.reason}`
        print(`{number} {text}`)
    return Ok(None)
"""


def shown(meaning: Meaning) -> list[str]:
    """The answers that a server with this understanding gives, one text for each."""
    found = []
    for request in meaning.requests:
        lines = [request.method.decode(), f"{request.host}:{request.port}", request.path, request.body.hex()]
        lines += [f"{name.encode().hex()}?{value.encode().hex()}" for name, value in grouped(request.query)]
        body = "unread" if request.path == "/unread" else "\n".join([*lines, *request.shown()])
        found.append(f"200 {'' if request.method == b'HEAD' else body}")
    return found + ([str(meaning.refusal)] if meaning.refusal else [])


def grouped(pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [pair for name in dict.fromkeys(name for name, _ in pairs) for pair in pairs if pair[0] == name]


def are_same(found: list[str], expected: list[str]) -> bool:
    """Python has one U+FFFD for a character that is cut off, and Sigil one for each of its bytes."""
    return [re.sub("(efbfbd)+", "?", text) for text in found] == [re.sub("(efbfbd)+", "?", text) for text in expected]


def answers_in(data: bytes, meaning: Meaning) -> list[str]:
    """The answers of the server. Only the requests tell which of them has no body."""
    found: list[str] = []
    while data:
        method = meaning.methods[len(found)] if len(found) < len(meaning.methods) else b"GET"
        answer = answer_of(data, method)
        assert answer.is_whole, data
        found.append(
            f"200 {answer.message.body.decode()}" if answer.status == 200 and answer.message else str(answer.status)
        )
        data = data[answer.at :]
    return found


def exchange(port: int, pieces: list[bytes]) -> bytes:
    with connect(port) as client:
        try:
            for piece in pieces:
                client.sendall(piece)
                if len(pieces) > 1:
                    time.sleep(0.0005)
            client.shutdown(socket.SHUT_WR)
        except OSError:
            pass  # A server that refuses the start does not take the rest.
        return read_all(client)


@pytest.mark.parametrize("asan", [False, True], ids=["plain", "asan"])
def test_requests(tmp_path: Path, asan: bool) -> None:
    binary = build(tmp_path, SERVER, asan=asan)
    problems: list[str] = []
    refused = [0]

    def work(worker: int, port: int) -> None:
        for number in range(worker, COUNT, WORKERS):
            random = Random(f"request {SEED} {number}")
            data = b"".join(random_request(random) for _ in range(random.choice([1, 1, 2, 3])))
            data = mutated(random, data)
            expected = shown(meaning := meaning_of(data))
            refused[0] += meaning.refusal > 0
            # Bytes that come after the server has closed can take the last answer with them.
            pieces = [data] if meaning.has_more else pieces_of(random, data)
            try:
                found = answers_in(exchange(port, pieces), meaning)
            except (AssertionError, OSError) as error:
                found = [f"{error!r}"]
            if not are_same(found, expected):
                problems.append(f"{number}: {data!r}\n  expected {expected}\n  found    {found}")

    with running(binary) as server:
        workers = [threading.Thread(target=work, args=(worker, server.port)) for worker in range(WORKERS)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
    assert not problems, f"{len(problems)} of {COUNT}\n" + "\n".join(problems[:10])
    # The messages have to be worth it: neither all right nor all wrong.
    assert COUNT * 0.15 < refused[0] < COUNT * 0.7


@pytest.mark.parametrize("asan", [False, True], ids=["plain", "asan"])
def test_answers(tmp_path: Path, asan: bool) -> None:
    binary = build(tmp_path, CLIENT, asan=asan)
    answers = []
    for number in range(COUNT):
        random = Random(f"answer {SEED} {number}")
        data = mutated(random, random_answer(random))
        answers.append((data, pieces_of(random, data)))

    def work(client: socket.socket) -> None:
        with client:
            client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            asked = b""
            while piece := client.recv(4096):
                asked += piece
                if not asked.endswith(b"\r\n\r\n"):
                    continue
                method, target = asked.split(b" ")[:2]
                asked = b""
                data, cut = answers[int(target[1:])]
                pieces = [*cut]  # The client can ask again.
                answer = answer_of(data, method)
                while pieces:
                    # What comes behind the answer has to come with its end. Later, no client could tell whose it is.
                    if sum(map(len, pieces[1:])) > len(data) - answer.at:
                        client.sendall(pieces.pop(0))
                        time.sleep(0.0005)
                    else:
                        client.sendall(b"".join(pieces))
                        break
                if not answer.is_whole:
                    return

    def quietly(client: socket.socket) -> None:
        try:
            work(client)
        except OSError:
            pass

    def accept() -> None:
        while True:
            try:
                client, _ = listener.accept()
            except OSError:
                return
            threading.Thread(target=quietly, args=(client,), daemon=True).start()

    listener = socket.create_server(("127.0.0.1", 0))
    threading.Thread(target=accept, daemon=True).start()
    try:
        done = subprocess.run(
            [str(binary), f"http://127.0.0.1:{listener.getsockname()[1]}", str(COUNT)],
            capture_output=True,
            text=True,
            timeout=60 + COUNT,
            env=os.environ | {"ASAN_OPTIONS": ASAN_OPTIONS},
        )
    finally:
        listener.shutdown(socket.SHUT_RDWR)
        listener.close()
    assert (done.returncode, done.stderr) == (0, "")
    problems = []
    for number, (line, (data, _)) in enumerate(zip(done.stdout.splitlines(), answers, strict=True)):
        answer = answer_of(data, b"HEAD" if number % 7 == 0 else b"GET")
        if answer.message is None:
            expected = f"{number} {answer.reason}"
        else:
            body = answer.reason or answer.message.body.hex()
            expected = f"{number} {answer.status} {','.join(answer.message.shown())} {body}"
        if not are_same([line], [expected]):
            problems.append(f"{data!r}\n  expected {expected}\n  found    {line}")
    assert not problems, f"{len(problems)} of {COUNT}\n" + "\n".join(problems[:10])
