"""The keep-alive workload gets every answer that it expects from its server. Nothing is timed here."""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from tests.benchmarks.keepalive.load import MIXES, answer_length, problem
from tests.e2e.native_harness import E2E_SKIP, HANG_SECONDS, ROOT

pytestmark = [pytest.mark.e2e, E2E_SKIP]

RUNNER = ROOT / "tests/benchmarks/keepalive/measure.py"


@pytest.mark.skipif(sys.platform != "linux", reason="the runner reads /proc")
def test_the_runner_checks_every_answer_of_each_server(tmp_path: Path) -> None:
    output = tmp_path / "report.json"
    counts = ["--pairs", "1", "--connections", "4", "--requests", "60", "--warmup", "20", "--output", str(output)]

    result = subprocess.run(
        [sys.executable, RUNNER, *counts], cwd=ROOT, capture_output=True, text=True, check=False, timeout=HANG_SECONDS
    )

    assert result.returncode == 0, result.stdout + result.stderr
    samples = json.loads(output.read_text())["samples"]
    assert set(samples) == set(MIXES)
    for mode, [[sample]] in samples.items():
        assert (sample["requests"], sample["errors"]) == (60, 0), (mode, sample["problems"])
        assert sample["cpu_us"] > 0 and sample["peak_rss_mib"] >= sample["rss_mib"] > 0, mode
        assert 0 < sample["p50_ms"] <= sample["p95_ms"] <= sample["p99_ms"], mode


GOOD = (
    b"HTTP/1.1 200 OK\r\ncontent-type: text/plain; charset=utf-8\r\ncontent-length: 2\r\n"
    b"date: Sun, 06 Nov 1994 08:49:37 GMT\r\n\r\nok"
)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b"200", b"503"),
        (b"text/plain", b"text/html"),
        (b"content-length: 2", b"content-length: 3"),
        (b"1994 08:49:37 GMT", b"1994"),
        (b"\r\n\r\n", b"\r\nconnection: close\r\n\r\n"),
        (b"\r\n\r\nok", b"\r\n\r\nno"),
    ],
    ids=["status", "content type", "content length", "date", "connection", "body"],
)
def test_the_client_rejects_a_wrong_answer(old: bytes, new: bytes) -> None:
    health = MIXES["routing"][0]
    assert health.target == "/health"
    assert answer_length(GOOD) == len(GOOD) and answer_length(GOOD[:-1]) is None
    assert problem(GOOD, health) is None

    assert problem(GOOD.replace(old, new), health) is not None


def test_the_mixes_keep_their_shares() -> None:
    found = {mode: sorted(Counter((each.method, each.target) for each in mix).values()) for mode, mix in MIXES.items()}

    assert found == {"http": [1, 1, 8], "routing": [1, 2, 3, 4], "json": [2, 2, 6]}
