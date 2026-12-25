"""When `std.system.process` children end: cancellation, dropped handles, program exit, and `process.exit`.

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
        "await time.sleep(time.milliseconds(100))",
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


def test_kill_on_drop_kills_when_nothing_names_the_child(tmp_path: Path) -> None:
    source = program(
        "let (output, waiting) = started(try await process.start('sh', ['-c', 'echo a; read x; echo b; exec sleep 600'],"
        " stdin=Stdio.Pipe, stdout=Stdio.Pipe, kill_on_drop=true))",
        # The Task that waits names the child: it lives, and gets the end of its input.
        "print(text((try await process.read(output, 2)) ?? []))",
        "print(text((try await process.read(output, 2)) ?? []))",
        "cancel(waiting)",
        # Only the death of the child ends its output.
        "print((try await process.read(output, 1)) is None)",
        prelude="fn started(child: Child) -> tuple[Pipe, Task[Result[ExitStatus, ProcessError]]]:\n"
        "    let output = process.stdout(child)\n"
        "    assert output is Pipe\n"
        "    return (output, process.wait(child))\n\n",
    )
    run_with_asan(tmp_path, source, "a\n\nb\n\ntrue\n")


def test_a_task_keeps_a_child_or_a_pipe_without_a_name(tmp_path: Path) -> None:
    source = program(
        "print(shown(try await process.wait(try await process.start('sh', ['-c', 'exit 3'], kill_on_drop=true))))",
        # The child gets the end of its input, although a Task waits for it.
        "print(shown(try await process.wait(try await process.start('cat', stdin=Stdio.Pipe, kill_on_drop=true))))",
        "print(text((try await output(try await process.start('echo', ['hi'], stdout=Stdio.Pipe))) ?? []))",
        prelude="fn output(child: Child) -> Task[Result[Option[list[byte]], ProcessError]]:\n"
        "    let pipe = process.stdout(child)\n"
        "    assert pipe is Pipe\n"
        "    return process.read(pipe, 10)\n\n",
    )
    run_with_asan(tmp_path, source, "exit 3\nexit 0\nhi\n\n")


def test_a_cancelled_wait_or_read_leaves_the_child_and_other_tasks_alone(tmp_path: Path) -> None:
    waiter = (
        "async fn finished(child: Child) -> string:\n"
        "    let status = await process.wait(child)\n"
        "    return 'finished'\n\n"
        "async fn ticks(count: int32) -> int32:\n"
        "    for i in 0..count:\n        await time.sleep(time.milliseconds(10))\n"
        "    return count\n\n"
    )
    source = program(
        "let child = try await process.start('sleep', ['30'], stdout=Stdio.Pipe)",
        "let waiting = spawn(finished(child))",
        "let output = process.stdout(child)",
        "let ticking = spawn(ticks(5))",
        "if output is Pipe:",
        "    let reading = spawn(process.read(output, 10))",
        "    await time.sleep(time.milliseconds(50))",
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
        "import std.files.fs as fs\nimport std.system.process as process\nfrom std.files.io import IoError\n\n"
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
    source = "import std.files.io as io\nimport std.chrono.time as time\n\nasync fn main() -> None:\n    print(io.stdout().is_terminal())\n"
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
