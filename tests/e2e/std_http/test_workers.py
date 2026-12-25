"""A server of std.network.http in several workers, where a handler that traps ends only its own worker.

Coverage program: docs/examples/04-expert/21m-http.sl.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.std_http.server_process import build, running, talk

pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """import std.system.env as env
import std.network.http as http
import std.concurrent.worker as worker
from std.network.http import HttpError, Request, Response
from std.concurrent.worker import WorkerError

async fn answer(request: Request) -> Result[Response, Error]:
    let numbers = [1, 2]
    return Ok(http.text(`{numbers.get(int64(request.url.query.get('at', '0')))}`))

async fn start(port: int32) -> Result[None, HttpError]:
    return await http.serve(answer, port=port, shared=true)

async fn keep(port: int32) -> Result[None, WorkerError]:
    loop:
        let failed = match await worker.join(try worker.spawn(start, port)):
            Ok(_) => false
            Err(_) => true
        if not failed:
            return Ok(None)

async fn main() -> Result[None, Error]:
    let port = int32(env.args().get(0))
    let first = spawn(keep(port))
    let second = spawn(keep(port))
    try await first
    try await second
    print('saved')
    return Ok(None)
"""


def test_a_worker_that_traps_gets_a_successor(tmp_path: Path) -> None:
    def ask(at: int) -> bytes:
        message = f"GET /?at={at} HTTP/1.1\r\nHost: h\r\nConnection: close\r\n\r\n"
        try:
            return talk(server.port, message.encode())
        except ConnectionError:
            return b""

    # A trap leaves the memory of its worker behind, which a sanitizer would report.
    with running(build(tmp_path, PROGRAM, asan=False)) as server:
        for _ in range(5):
            assert ask(2) == b""
            # The other worker may not have opened its port yet, and this one needs some milliseconds to come back.
            end = time.monotonic() + 20
            while not ask(1):
                assert time.monotonic() < end, "no worker answers"
                time.sleep(0.01)
            answers = [ask(1) for _ in range(20)]
            # The connections that waited in the worker that ended are lost, too.
            assert sum(answer.endswith(b"\r\n\r\n2") for answer in answers) >= 10
    assert server.output == "saved\n" and server.errors.count("index 2 out of range for length 2") == 5
