"""The example service as somebody would run it: settings from outside, workers for one port, and a stop."""

import http.client
import json
import os
import signal
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, ROOT, compile_program
from tests.e2e.std_http.server_process import connect, free_port

# Coverage: docs/examples/04-expert/34-web-service/main.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP]
SOURCE = ROOT / "docs/examples/04-expert/34-web-service/main.sl"
FORM = {"content-type": "application/x-www-form-urlencoded"}


def ask(port: int, method: str, path: str, body: str = "", headers: dict[str, str] | None = None):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        client.request(method, path, body or None, headers or {})
        answer = client.getresponse()
        return answer.status, answer.read().decode(), answer.headers
    finally:
        client.close()


@pytest.fixture(scope="module")
def binary(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("service")
    built = compile_program(SOURCE, folder)
    assert built.returncode == 0, built.stderr
    return folder / "main"


@pytest.fixture
def service(
    binary: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[subprocess.Popen[str], int]]:
    monkeypatch.delenv("LOG_FORMAT", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    port = free_port()
    names = {"PORT": str(port), "WORKERS": "3", "PASSWORD": "a long one", "DATABASE": str(tmp_path / "n.db")}
    process = subprocess.Popen([binary], cwd=ROOT, env=os.environ | names, stderr=subprocess.PIPE, text=True)
    try:
        end = time.monotonic() + 30
        while True:
            try:
                connect(port).close()
                break
            except OSError:
                assert process.poll() is None and time.monotonic() < end, "the service did not start"
                time.sleep(0.05)
        yield process, port
    finally:
        process.kill()
        process.communicate()


def test_the_workers_share_the_sessions_and_the_notes(service: tuple[subprocess.Popen[str], int]) -> None:
    process, port = service
    assert ask(port, "POST", "/login", "password=no", FORM)[0] == 403
    status, _, headers = ask(port, "POST", "/login", "password=a+long+one", FORM)
    assert status == 303
    owner = {"cookie": headers["set-cookie"].split(";")[0]}
    # A connection for each request, so that the system gives them to all workers.
    for number in range(20):
        status, body, _ = ask(port, "POST", "/notes", json.dumps({"text": f"note {number}"}), owner)
        assert (status, json.loads(body)) == (201, {"id": number + 1, "text": f"note {number}"})
    assert len(json.loads(ask(port, "GET", "/notes", headers=owner)[1])) == 20
    assert ask(port, "GET", "/notes", headers={"cookie": owner["cookie"] + "0"})[0] == 401
    process.send_signal(signal.SIGTERM)
    log = process.communicate(timeout=30)[1]
    assert process.returncode == 0, log
    assert log.count("a worker ended") == 3 and log.count("status=201") == 20
    assert "a long one" not in log and "a+long+one" not in log


def test_a_service_without_a_password_does_not_start(binary: Path, tmp_path: Path) -> None:
    names = {"PORT": "1", "DATABASE": str(tmp_path / "n.db")}
    result = subprocess.run([binary], cwd=ROOT, env=os.environ | names, capture_output=True, text=True, timeout=30)
    assert "a service needs a PASSWORD" in result.stderr
