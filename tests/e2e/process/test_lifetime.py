"""When `std.process` children end: cancellation, dropped handles, program exit, and `process.exit`.

Coverage program: docs/examples/04-expert/21d-child-processes.sl.
"""

import os
import subprocess
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import ASAN_OPTIONS, E2E_SKIP, binaries, run_asan_binary, run_with_asan
from tests.e2e.process.programs import PRELUDE, gone, program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def sleeper(marker: str) -> str:
    """A child that sleeps for a long time, found again by the marker in its command line: GNU sleep adds up its
    arguments, so the marker is a tiny duration."""
    return f"'sleep', ['30', '{marker}']"


def marker(test: int) -> str:
    return f"0.000{os.getpid()}{test}"


def check_ends_children(tmp_path: Path, source: str, marker: str, expected: str, exit_code: int = 0) -> None:
    """Run natively and under ASan; each run ends at once, and none of its children outlives it."""
    for binary in binaries(tmp_path, source.replace("MARKER", marker)):
        started = time.monotonic()
        result = run_asan_binary(binary)
        assert (result.returncode, result.stdout) == (exit_code, expected), result.stderr
        assert time.monotonic() - started < 10
        assert gone(marker)


def test_cancelling_run_kills_and_reaps_its_child(tmp_path: Path) -> None:
    source = program(
        f"let task = spawn(process.run({sleeper('MARKER')}))",
        "let slept = await io.sleep(100)",
        "cancel(task)",
        "print('cancelled')",
    )
    check_ends_children(tmp_path, source, marker(1), "cancelled\n")


def test_the_end_of_async_main_kills_children_that_still_run(tmp_path: Path) -> None:
    source = program(
        f"let child = try await process.start({sleeper('MARKER')})",
        "let kept = try await process.start('sleep', ['30'])",
        "print('started')",
    )
    check_ends_children(tmp_path, source, marker(2), "started\n")


def test_kill_on_drop_kills_when_the_last_alias_goes(tmp_path: Path) -> None:
    # Only the first child asks for it; the end of main kills the second.
    source = program(
        "let waits: list[Task[Result[ExitStatus, ProcessError]]] = []",
        "for i in 0..2:",
        f"    let child = try await process.start({sleeper('MARKER')}, kill_on_drop=i == 0)",
        "    waits.append(spawn(process.wait(child)))",
        "print(shown(try await waits.get(0)))",
        "cancel(waits.get(1))",
    )
    check_ends_children(tmp_path, source, marker(3), "signal 9\n")


def test_a_cancelled_wait_or_read_leaves_the_child_and_other_tasks_alone(tmp_path: Path) -> None:
    waiter = (
        "async fn finished(child: Child) -> string:\n"
        "    let status = await process.wait(child)\n"
        "    return 'finished'\n\n"
        "async fn ticks(count: int32) -> int32:\n"
        "    for i in 0..count:\n        let slept = await io.sleep(10)\n"
        "    return count\n\n"
    )
    source = program(
        "let child = try await process.start('sleep', ['30'], stdout=Stdio.Pipe)",
        "let waiting = spawn(finished(child))",
        "let output = process.stdout(child)",
        "let ticking = spawn(ticks(5))",
        "if output is Pipe:",
        "    let reading = spawn(process.read(output, 10))",
        "    let slept = await io.sleep(50)",
        "    cancel(reading)",
        "cancel(waiting)",
        "print(await ticking)",
        "print(word(process.kill(child, process.SIGKILL)))",
        "print(shown(try await process.wait(child)))",
        prelude=waiter,
    )
    run_with_asan(tmp_path, source, "5\nok\nsignal 9\n")


def test_exit_ends_the_program_at_once_and_kills_its_children(tmp_path: Path) -> None:
    source = program(
        f"let child = try await process.start({sleeper('MARKER')})",
        "print('leaving')",
        "try:",
        "    process.exit(259)",
        "finally:",
        "    print('cleanup')",
    )
    check_ends_children(tmp_path, source, marker(4), "leaving\n", exit_code=3)


def test_exit_from_a_synchronous_main_flushes_open_files(tmp_path: Path) -> None:
    target = tmp_path / "written.txt"
    source = (
        "import std.fs as fs\nimport std.process as process\nfrom std.io import IoError\n\n"
        "fn main() -> Result[None, IoError]:\n"
        f"    let file = try fs.create('{target}')\n"
        "    try file.write('kept')\n"
        "    print('bye')\n"
        "    process.exit(4)\n"
        "    print('unreachable')\n"
        "    return Ok(None)\n"
    )
    for binary in binaries(tmp_path, source):
        target.unlink(missing_ok=True)
        result = run_asan_binary(binary)
        assert (result.returncode, result.stdout, target.read_text()) == (4, "bye\n", "kept")


def test_is_terminal_tells_a_terminal_from_a_pipe(tmp_path: Path) -> None:
    source = "import std.io as io\n\nasync fn main() -> None:\n    print(io.stdout().is_terminal())\n"
    source += "    print(io.stdin().is_terminal())\n"
    for binary in binaries(tmp_path, source):
        piped = run_asan_binary(binary)
        assert piped.stdout == "false\nfalse\n"
        leader, follower = os.openpty()
        try:
            env = {**os.environ, "ASAN_OPTIONS": ASAN_OPTIONS}
            subprocess.run([binary], stdout=follower, stdin=subprocess.DEVNULL, env=env, timeout=30, check=True)
            assert os.read(leader, 100).replace(b"\r\n", b"\n") == b"true\nfalse\n"
        finally:
            os.close(leader)
            os.close(follower)


def test_a_closed_file_is_not_a_terminal(tmp_path: Path) -> None:
    source = (
        f"{PRELUDE}fn main() -> None:\n    let out = io.stdout()\n"
        "    let closed = out.close()\n    print(out.is_terminal())\n"
    )
    run_with_asan(tmp_path, source, "false\n")
