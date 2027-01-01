"""Native tests of std.system.log. Coverage program: docs/examples/02-intermediate/37-logging.sl."""

from __future__ import annotations

import json
import os
import re
import select
import socket
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.e2e.native_harness import ASAN_OPTIONS, E2E_SKIP, binaries, run_with_asan

pytestmark = E2E_SKIP

HEAD = """
import std.files.fs as fs
import std.system.log as log
import std.numbers.math as math
from std.system.log import Format, Level
from std.system.settings import Secret

"""
TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z")


@pytest.fixture(autouse=True)
def clear_log_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOG_FORMAT", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)


def main(body: str) -> str:
    lines = "\n".join(f"    {line}" if line else line for line in body.strip("\n").splitlines())
    return f"{HEAD}fn main() -> Result[None, Error]:\n{lines}\n    return Ok(None)\n"


def run(program: Path, **environment: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(program)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        env={**os.environ, "ASAN_OPTIONS": ASAN_OPTIONS, **environment},
    )


def without_time(text: str) -> str:
    return TIME.sub("T", text)


LINES = r"""
log.info('listening', {'port': 8080})
log.debug('hidden')
let request = log.with_fields({'request': 'a81f', 'user': 'ana'})
request.warn('done', {'ms': 12.5, 'user': 'bia', 'a b': 'c d', 'list': [1, 'x', None], 'none': None})
request.error('fake\n2026-12-25T10:00:00.000Z INFO  ok \u{1b}[2J\u{9b}', {'key': 'a=b', 'text': 'q"\r\n', 'empty': ''})
log.info('secret', {'a': Secret('hidden').to_json(), 'b': `{Secret('hidden')}`})
log.info('numbers', {'huge': math.exp(1000.0), 'level': 3})
print(log.enabled(Level.Debug))
"""


def test_lines_as_text_and_as_json(tmp_path: Path) -> None:
    for program in binaries(tmp_path, main(LINES)):
        result = run(program)
        assert (result.returncode, result.stdout) == (0, "false\n")
        assert without_time(result.stderr) == (
            "T INFO  listening port=8080\n"
            'T WARN  done request=a81f user=bia ms=12.5 "a b"="c d" list=[1,"x",null] none=null\n'
            "T ERROR fake\\nT INFO  ok \\u001B[2J\\u009B request=a81f user=ana "
            'key="a=b" text="q\\"\\r\\n" empty=""\n'
            "T INFO  secret a=*** b=***\n"
            'T INFO  numbers huge="inf" level=3\n'
        )

        # The environment wins, whatever the case of its letters is.
        result = run(program, LOG_LEVEL="Debug", LOG_FORMAT="JSON")
        assert result.stdout == "true\n"
        found = [json.loads(line) for line in result.stderr.splitlines()]
        for line in found:
            written = datetime.fromisoformat(line.pop("time"))
            assert abs(datetime.now(UTC) - written) < timedelta(minutes=1)
        assert found == [
            {"level": "info", "message": "listening", "port": 8080},
            {"level": "debug", "message": "hidden"},
            {
                **{"level": "warn", "message": "done", "request": "a81f", "user": "bia", "ms": 12.5, "a b": "c d"},
                **{"list": [1, "x", None], "none": None},
            },
            {
                **{"level": "error", "message": "fake\n2026-12-25T10:00:00.000Z INFO  ok \x1b[2J\x9b"},
                **{"request": "a81f", "user": "ana", "key": "a=b", "text": 'q"\r\n', "empty": ""},
            },
            {"level": "info", "message": "secret", "a": "***", "b": "***"},
            {"level": "info", "message": "numbers", "huge": "inf", "level_": 3},
        ]

        result = run(program, LOG_LEVEL="loud", LOG_FORMAT="xml")
        assert len(result.stderr.splitlines()) == 5


def test_setup_chooses_the_level_and_the_file(tmp_path: Path) -> None:
    """A moved file gets a successor, and a file that nobody can write stops nothing."""
    body = f"""
let path = '{tmp_path}/a.log'
if fs.exists(path):
    try fs.remove(path)
log.setup(level=Level.Warn, file=path)
log.info('hidden')
log.warn('one')
try fs.rename(path, '{tmp_path}/old.log')
log.warn('two')
try fs.remove(path)
log.error('three')
log.setup(level=Level.Error, format=Format.Json, file='/dev/full')
log.error('lost')
log.setup(file=path)
log.info('four')
print('end')
"""
    run_with_asan(tmp_path, main(body), "end\n")
    assert without_time((tmp_path / "old.log").read_text()) == "T WARN  one\n"
    assert without_time((tmp_path / "a.log").read_text()) == "T ERROR three\nT INFO  four\n"


def test_lines_go_to_stderr_while_their_file_cannot_be_opened(tmp_path: Path) -> None:
    body = f"""
let folder = '{tmp_path}/missing'
if fs.exists(folder):
    try fs.remove_dir(folder, recursive=true)
log.setup(file=`{{folder}}/a.log`)
log.info('one')
log.info('two')
try fs.make_dir(folder)
log.info('three')
"""
    for program in binaries(tmp_path, main(body)):
        result = run(program)
        first, *lines = result.stderr.splitlines(keepends=True)
        assert first == f"cannot open the log file '{tmp_path}/missing/a.log': No such file or directory\n"
        assert without_time("".join(lines)) == "T INFO  one\nT INFO  two\n"
        assert without_time((tmp_path / "missing/a.log").read_text()) == "T INFO  three\n"


@pytest.mark.parametrize("target", ["closed pipe", "closed descriptor"])
def test_a_log_that_nobody_reads_stops_nothing(tmp_path: Path, target: str) -> None:
    for program in binaries(tmp_path, main("for _ in 0..3:\n    log.info('lost')\nprint('end')")):
        reader, writer = os.pipe()
        os.close(reader)
        command = [str(program)] if target == "closed pipe" else ["sh", "-c", f"exec {program} 2>&-"]
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=writer, text=True, check=False, timeout=60)
        os.close(writer)
        assert (result.returncode, result.stdout) == (0, "end\n")


def test_a_line_of_a_server_arrives_while_it_runs(tmp_path: Path) -> None:
    source = """import std.system.log as log
import std.system.process as process

async fn main() -> Result[None, Error]:
    log.info('ready')
    let _ = await process.wait_for_stop()
    return Ok(None)
"""
    for program in binaries(tmp_path, source):
        environment = {**os.environ, "ASAN_OPTIONS": ASAN_OPTIONS}
        server = subprocess.Popen([program], stderr=subprocess.PIPE, text=True, env=environment)
        try:
            assert server.stderr is not None
            arrived, _, _ = select.select([server.stderr], [], [], 60)
            assert arrived, "no line while the server runs"
            assert without_time(server.stderr.readline()) == "T INFO  ready\n"
            assert server.poll() is None
        finally:
            server.kill()
            server.wait()


def test_the_standard_output_takes_lines_between_those_of_print(tmp_path: Path) -> None:
    source = main("log.setup(file='/dev/stdout')\nprint('one')\nlog.info('two')\nprint('three')")
    for program in binaries(tmp_path, source):
        path = tmp_path / "out.log"
        path.write_text("old\n")
        with path.open("w") as output:
            subprocess.run([program], stdout=output, check=True, timeout=60, env={**os.environ, "ASAN_OPTIONS": ASAN_OPTIONS})
        assert without_time(path.read_text()) == "one\nT INFO  two\nthree\n"
        ours, theirs = socket.socketpair()
        with ours, theirs:
            subprocess.run([program], stdout=theirs.fileno(), check=True, timeout=60, env={**os.environ, "ASAN_OPTIONS": ASAN_OPTIONS})
            theirs.close()
            received = b"".join(iter(lambda: ours.recv(4096), b""))
        assert without_time(received.decode()) == "one\nT INFO  two\nthree\n"


def test_print_arrives_while_an_async_program_waits(tmp_path: Path) -> None:
    source = """import std.system.process as process

async fn main() -> Result[None, Error]:
    print('ready')
    let _ = await process.wait_for_stop()
    return Ok(None)
"""
    for program in binaries(tmp_path, source):
        environment = {**os.environ, "ASAN_OPTIONS": ASAN_OPTIONS}
        server = subprocess.Popen([program], stdout=subprocess.PIPE, text=True, env=environment)
        try:
            assert server.stdout is not None
            arrived, _, _ = select.select([server.stdout], [], [], 60)
            assert arrived, "no text while the program runs"
            assert server.stdout.readline() == "ready\n"
            assert server.poll() is None
        finally:
            server.kill()
            server.wait()


def test_lines_of_workers_do_not_mix(tmp_path: Path) -> None:
    source = f"""
import std.system.log as log
import std.concurrent.worker as worker
from std.system.log import Format
from std.concurrent.worker import Worker, WorkerError

fn work(number: int32) -> int32:
    let mine = log.with_fields({{'worker': number}})
    for line in 0..200:
        mine.info('x', {{'line': line, 'long': 'y'.repeat(5000)}})
    return number

async fn main() -> Result[None, WorkerError]:
    log.setup(format=Format.Json, file='{tmp_path}/all.log')
    let started: list[Worker[int32]] = []
    for number in 0..4:
        started.append(try worker.spawn(work, number))
    for one in started:
        try await worker.join(one)
    return Ok(None)
"""
    for program in binaries(tmp_path, source):
        (tmp_path / "all.log").unlink(missing_ok=True)
        result = run(program)
        assert (result.returncode, result.stderr) == (0, "")
        found = [json.loads(line) for line in (tmp_path / "all.log").read_text().splitlines()]
        for number in range(4):
            assert [line["line"] for line in found if line["worker"] == number] == list(range(200))
