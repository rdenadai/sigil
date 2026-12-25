"""Programs that use `std.io`, run natively and under AddressSanitizer.

Coverage program: docs/examples/04-expert/21-async-await.sl.
"""

import os
import resource
import signal
import subprocess
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import (
    E2E_SKIP,
    binaries,
    compile_program,
    run_asan_binary,
    run_limited,
    run_program,
    run_with_asan,
)

pytestmark = [pytest.mark.e2e, E2E_SKIP]

IMPORTS = "import std.encoding as encoding\nimport std.io as io\nfrom std.io import IoError\n\n"
# Prints one line of input, or EOF.
READER = (
    "async fn reader(name: string) -> Result[None, IoError]:\n"
    "    let held: list[string] = ['held', name]\n"
    "    let line = (try await io.read_line()) ?? 'EOF'\n"
    "    print(`{name}: {line} {len(line)} {len(held)}`)\n"
    "    return Ok(None)\n\n"
)
BLOCKED_READER = (
    IMPORTS + READER + "async fn main() -> Result[None, IoError]:\n"
    "    let blocked = spawn(reader('blocked'))\n"
    "    let sleeper = spawn(io.sleep(60000))\n"
    "    try await io.sleep(50)\n"
    "    cancel(blocked)\n"
    "    cancel(sleeper)\n"
    "    print('done')\n"
    "    return Ok(None)\n"
)


def test_overlapping_sleeps_take_as_long_as_one(tmp_path: Path) -> None:
    source = IMPORTS + (
        "async fn nap(name: string, ms: int64) -> Result[string, IoError]:\n"
        "    let held = `{name} woke`\n"
        "    try await io.sleep(ms)\n"
        "    return Ok(held)\n\n"
        "async fn main() -> Result[None, IoError]:\n"
        "    let naps: list[Task[Result[string, IoError]]] = []\n"
        "    for i in 0..10:\n        naps.append(spawn(nap(`{i}`, 500)))\n"
        "    for nap in naps:\n        print(try await nap)\n"
        "    return Ok(None)\n"
    )
    for binary in binaries(tmp_path, source):
        started = time.perf_counter()
        result = run_asan_binary(binary)
        elapsed = time.perf_counter() - started
        assert (result.returncode, result.stdout) == (0, "".join(f"{i} woke\n" for i in range(10))), result.stderr
        # One after the other they would take 5 s.
        assert 0.5 <= elapsed < 4


def test_sleep_order_invalid_durations_and_zero(tmp_path: Path) -> None:
    source = IMPORTS + (
        "async fn nap(name: string, ms: int64) -> None:\n"
        "    match await io.sleep(milliseconds=ms):\n"
        "        Err(e) => print(`{name} [{e.reason}] {e.message}`)\n"
        "        _ => print(name)\n\n"
        "async fn ready(name: string) -> None:\n"
        "    print(name)\n\n"
        "async fn main() -> None:\n"
        "    let naps = [nap('late', 200), nap('zero', 0), nap('early', 20), nap('negative', -1), ready('ready')]\n"
        "    for task in naps:\n"
        "        let _ = spawn(task)\n"
        "    for task in naps:\n"
        "        await task\n"
        "    let pause = io.sleep\n"
        "    let shared = spawn(pause(-5))\n"
        "    for i in 0..2:\n"
        "        match await shared:\n"
        "            Err(e) => print(e.reason)\n"
        "            _ => print('slept')\n"
    )
    expected = (
        "ready\nnegative [InvalidArgument] sleep: milliseconds must not be negative\n"
        "zero\nearly\nlate\nInvalidArgument\nInvalidArgument\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_cold_tasks_and_utf8_helpers_work_in_a_synchronous_main(tmp_path: Path) -> None:
    source = IMPORTS + (
        "fn main() -> None:\n"
        "    let nap = io.sleep(60000)\n"
        "    let line = io.read_line()\n"
        "    cancel(line)\n"
        "    let data = encoding.utf8('é€')\n"
        "    print(data)\n"
        "    data.append(byte(255))\n"
        "    data.append(byte(65))\n"
        "    print(encoding.from_utf8_lossy(data))\n"
        "    print(data |> encoding.from_utf8_lossy |> encoding.utf8)\n"
        "    print(encoding.utf8('') == encoding.utf8(encoding.from_utf8_lossy([])))\n"
    )
    expected = "[195, 169, 226, 130, 172]\né€\ufffdA\n[195, 169, 226, 130, 172, 239, 191, 189, 65]\ntrue\n"
    run_with_asan(tmp_path, source, expected)


def test_readers_get_lines_in_fifo_order_until_the_end(tmp_path: Path) -> None:
    source = IMPORTS + (
        READER + "async fn main() -> Result[None, IoError]:\n"
        "    let readers = [reader('a'), reader('b'), reader('c'), reader('d'), reader('e'), reader('f')]\n"
        "    for task in readers:\n"
        "        let _ = spawn(task)\n"
        "    for task in readers:\n"
        "        try await task\n"
        "    return Ok(None)\n"
    )
    data = b"one\r\n\nb\xffd \xe2\x82\nlast\r"
    expected = "a: one 3 2\nb:  0 2\nc: b\ufffdd \ufffd\ufffd 6 2\nd: last 4 2\ne: EOF 3 2\nf: EOF 3 2\n"
    for binary in binaries(tmp_path, source):
        result = run_bytes(binary, data)
        assert (result.returncode, result.stdout.decode()) == (0, expected), result.stderr


def run_bytes(binary: Path, data: bytes) -> subprocess.CompletedProcess[bytes]:
    environment = {**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1:exitcode=99"}
    return subprocess.run([binary], input=data, env=environment, capture_output=True, check=False, timeout=30)


def test_lines_longer_than_a_chunk_and_many_short_lines(tmp_path: Path) -> None:
    source = IMPORTS + (
        "async fn main() -> Result[None, IoError]:\n"
        "    let count = 0\n"
        "    let total = 0\n"
        "    let open = true\n"
        "    loop open:\n"
        "        let line = (try await io.read_line()) ?? 'EOF'\n"
        "        open := line != 'EOF'\n"
        "        if open:\n"
        "            count++\n"
        "            total += int32(len(line))\n"
        "    print(`{count} {total}`)\n"
        "    return Ok(None)\n"
    )
    data = b"x" * 300_000 + b"\n" + b"short\n" * 50_000 + b"y" * 70_000
    for binary in binaries(tmp_path, source):
        result = run_bytes(binary, data)
        assert (result.returncode, result.stdout) == (0, b"50002 620000\n"), result.stderr


def test_a_cancelled_reader_leaves_its_bytes_for_the_next_one(tmp_path: Path) -> None:
    source = IMPORTS + (
        READER + "async fn main() -> Result[None, IoError]:\n"
        "    let first = spawn(reader('first'))\n"
        "    let direct = spawn(io.read_line())\n"
        "    let second = spawn(reader('second'))\n"
        "    try await io.sleep(200)\n"
        "    cancel(first)\n"
        "    cancel(direct)\n"
        "    try await second\n"
        "    try await reader('third')\n"
        "    return Ok(None)\n"
    )
    for binary in binaries(tmp_path, source):
        with subprocess.Popen(
            [binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        ) as process:
            assert process.stdin is not None
            process.stdin.write(b"par")
            process.stdin.flush()
            time.sleep(0.6)  # the first reader is gone by now; the result is the same when it is not
            output, error = process.communicate(b"tial\nend", timeout=30)
        assert (process.returncode, output) == (0, b"second: partial 7 2\nthird: end 3 2\n"), error


def test_the_exit_does_not_wait_for_a_blocked_reader_or_a_cancelled_sleep(tmp_path: Path) -> None:
    for binary in binaries(tmp_path, BLOCKED_READER):
        # Nobody writes to the pipe or closes it, so the read never returns.
        read_end, write_end = os.pipe()
        try:
            result = subprocess.run([binary], stdin=read_end, capture_output=True, text=True, check=False, timeout=20)
            assert (result.returncode, result.stdout) == (0, "done\n"), result.stderr
            assert os.get_blocking(read_end)
        finally:
            os.close(read_end)
            os.close(write_end)


def test_a_wait_outlives_a_cancelled_awaiter_while_something_still_wants_it(tmp_path: Path) -> None:
    source = IMPORTS + (
        "async fn wait(task: Task[Result[None, IoError]], name: string) -> None:\n"
        "    let result = await task\n"
        "    print(name)\n\n"
        "async fn main() -> Result[None, IoError]:\n"
        "    let held = io.sleep(60)\n"
        "    let gone = spawn(wait(held, 'gone'))\n"
        "    let other = spawn(wait(held, 'other'))\n"
        "    try await io.sleep(1)\n"
        "    cancel(gone)\n"
        "    try await io.sleep(1)\n"
        "    cancel(other)\n"
        "    try await held\n"
        "    print('held')\n"
        "    let _ = spawn(io.sleep(300))\n"
        "    return Ok(None)\n"
    )
    for binary in binaries(tmp_path, source):
        started = time.perf_counter()
        result = run_asan_binary(binary)
        assert (result.returncode, result.stdout) == (0, "held\n"), result.stderr
        # main joins the spawned sleep although its handle was dropped.
        assert time.perf_counter() - started >= 0.36


def test_read_line_waits_on_a_nonblocking_descriptor(tmp_path: Path) -> None:
    source = IMPORTS + READER + "async fn main() -> Result[None, IoError]:\n    return await reader('only')\n"
    for binary in binaries(tmp_path, source):
        read_end, write_end = os.pipe()
        os.set_blocking(read_end, False)
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        with subprocess.Popen([binary], stdin=read_end, stdout=subprocess.PIPE) as process:
            os.close(read_end)
            time.sleep(1)
            os.write(write_end, b"late\n")
            os.close(write_end)
            output, _ = process.communicate(timeout=30)
        assert (process.returncode, output) == (0, b"only: late 4 2\n")
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        # Retrying the read in a loop would use the whole second.
        assert after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime < 0.5


def test_a_failed_read_is_an_error_for_one_reader(tmp_path: Path) -> None:
    source = IMPORTS + (
        "async fn main() -> Result[None, IoError]:\n"
        "    let first = spawn(io.read_line())\n"
        "    let second = spawn(io.read_line())\n"
        "    match await second:\n"
        "        Err(e) => print(`{e.reason} {e.message}`)\n"
        "        _ => print('read')\n"
        "    try await first\n"
        "    return Ok(None)\n"
    )
    for binary in binaries(tmp_path, source):
        directory = os.open(tmp_path, os.O_RDONLY)
        try:
            result = subprocess.run([binary], stdin=directory, capture_output=True, text=True, check=False, timeout=30)
        finally:
            os.close(directory)
        assert result.returncode == 1
        assert result.stdout == "Other { errno: 21 } read_line: Is a directory\n"
        assert result.stderr == "io error [Other]: read_line: Is a directory\n"


def test_reading_after_input_failed(tmp_path: Path) -> None:
    source = IMPORTS + (
        "let first = input()\n\n"
        "async fn main() -> Result[None, IoError]:\n"
        "    print(`[{first}]`)\n"
        "    print((try await io.read_line()) ?? 'none')\n"
        "    return Ok(None)\n"
    )
    # The event loop replaces a closed standard input by /dev/null, which only ends.
    cases = [
        ("<.", 1, "[]\n", "io error [Other]: read_line: Is a directory\n"),
        ("<&-", 0, "[]\nnone\n", ""),
    ]
    for binary in binaries(tmp_path, source):
        for redirection, status, stdout, stderr in cases:
            command = ["sh", "-c", f'exec "$0" {redirection}', str(binary)]
            result = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, check=False, timeout=30)
            assert (result.returncode, result.stdout, result.stderr) == (status, stdout, stderr)


@pytest.mark.skipif(os.geteuid() == 0, reason="the limit does not hold for root")
def test_read_line_says_that_its_thread_cannot_start(tmp_path: Path) -> None:
    run_program(tmp_path, BLOCKED_READER, capture_native_output=True)
    result = run_limited(tmp_path / "build" / "program", resource.RLIMIT_NPROC, 1)
    message = "cannot start reading the standard input: resource temporarily unavailable\n"
    assert (result.returncode, result.stderr) == (-signal.SIGABRT, message)


def test_async_main_prints_the_io_error_and_exits_with_one(tmp_path: Path) -> None:
    source = IMPORTS + (
        "async fn check(ms: int64) -> Result[None, IoError]:\n"
        "    let held = `held {ms}`\n"
        "    try await io.sleep(ms)\n"
        "    print(held)\n"
        "    return Err(IoError { reason: io.IoReason.NotFound, message: `é {held}` })\n\n"
        "async fn main() -> Result[None, IoError]:\n"
        "    match await check(-1):\n"
        "        Err(e) => print(e.reason)\n"
        "        _ => print('ok')\n"
        "    try await check(1)\n"
        "    print('never')\n"
        "    return Ok(None)\n"
    )
    for binary in binaries(tmp_path, source):
        result = run_asan_binary(binary)
        assert result.returncode == 1
        assert result.stdout == "InvalidArgument\nheld 1\n"
        assert result.stderr == "io error [NotFound]: é held 1\n"


def test_managed_values_survive_waits_on_the_loop(tmp_path: Path) -> None:
    source = IMPORTS + (
        "class Log:\n    lines: list[string]\n\n"
        "    fn new(lines: list[string]) -> None:\n        self.lines = lines\n\n"
        "    async fn collect(self, ms: int64) -> Result[int64, IoError]:\n"
        "        let table = {'ms': `{ms}`}\n"
        "        try:\n"
        "            try await io.sleep(ms)\n"
        "            let line = (try await io.read_line()) ?? 'none'\n"
        "            let ms_text = table.get('ms', '')\n"
        "            self.lines.append(`{line}{ms_text}`)\n"
        "        finally:\n"
        "            self.lines.append(`end {ms}`)\n"
        "        return Ok(len(self.lines))\n\n"
        "async fn main() -> Result[None, IoError]:\n"
        "    let log = Log([])\n"
        "    let slow = spawn(log.collect(60))\n"
        "    let fast = spawn(log.collect(1))\n"
        "    let stopped = spawn(log.collect(60000))\n"
        "    try await fast\n"
        "    cancel(stopped)\n"
        "    print(try await slow)\n"
        "    print(log.lines)\n"
        "    return Ok(None)\n"
    )
    run_with_asan(tmp_path, source, "5\n[a1, end 1, end 60000, b60, end 60]\n", input_data="a\nb\n", optimize=True)


def test_async_tests_can_wait_on_std_io(tmp_path: Path) -> None:
    program = tmp_path / "io_test.sl"
    program.write_text(
        "import std.encoding as encoding\nimport std.io as io\n\n"
        "test 'sleeps':\n"
        "    let slept = match await io.sleep(1):\n"
        "        Err(e) => `{e.reason}`\n"
        "        _ => 'slept'\n"
        "    assert slept == 'slept'\n\n"
        "test 'encodes without waiting':\n"
        "    assert len(encoding.utf8('é')) == 2\n"
    )
    result = compile_program(program, tmp_path / "build", "--test")
    assert result.returncode == 0, result.stdout + result.stderr
