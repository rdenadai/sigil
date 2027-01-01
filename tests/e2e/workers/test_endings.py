"""How workers end: they trap, are cancelled, outlive their handles, or keep the program alive.

docs/examples/04-expert/21f-workers.sl
"""

from __future__ import annotations

import os
import resource
import signal
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import compiler_command, E2E_SKIP, asan_binary, require_asan, run_limited
from tests.e2e.workers.programs import build, run, run_everywhere, run_with_tsan

ROOT = Path(__file__).parents[3]

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# Each entry traps in another place: generated code, a runtime function, a fiber of a Task or of a generator.
TRAPS = {
    "index": ("return [1].get(value)", "Runtime error: list.get: index 5 out of range for length 1"),
    "division": ("return value % (value - 5)", "invalid operation"),
    "junction": (
        "print(any(1, 2)[value])\n    return 1",
        "Runtime error: junction index 5 out of range for length 2",
    ),
    "assertion": ("assert(value in [6])\n    return 1", "assertion failed: assert(value in [6])\n  --> program.sl:10:5"),
    "parse": ("return int32(`x{value}`)", "cannot parse 'x5' as int32"),
    "frozen": (
        "let rows = ([value],)\n    let (row,) = rows\n    row.append(1)\n    return 1",
        "cannot change a frozen list",
    ),
    "generator": (
        "let items = to_list(broken(value))\n    return 1",
        "Runtime error: list.get: index 5 out of range for length 1",
    ),
}


@pytest.mark.parametrize("trap", TRAPS)
def test_a_trap_ends_only_the_worker(tmp_path: Path, trap: str) -> None:
    body, message = TRAPS[trap]
    source = f"""fn broken(value: int32) -> Iterator[int32]:
    yield 1
    yield [1].get(value)

fn entry(value: int32) -> int32:
    print('before')
    {body}

async fn main() -> Result[None, WorkerError]:
    let failed = try worker.spawn(entry, 5)
    print(await worker.join(failed))
    print(await worker.join(failed))
    print(try await worker.join(try worker.spawn(ok, 7)))
    return Ok(None)

fn ok(value: int32) -> int32:
    return value
"""
    shown = f"Err(WorkerError {{ reason: Trapped, message: {message} }})\n"
    binary = build(tmp_path, source)
    result = run(binary)
    assert result.stderr == f"worker trapped: {message}\n"
    assert (result.returncode, result.stdout) == (0, f"before\n{shown}{shown}7\n")
    run_with_tsan(tmp_path, result.stdout, stderr=result.stderr)


def test_a_trap_in_a_task_leaves_the_program_alone(tmp_path: Path) -> None:
    source = """import std.files.io as io
import std.chrono.time as time

async fn child(value: int32) -> int32:
    await time.sleep(time.milliseconds(1))
    return [1].get(value)

async fn entry(value: int32) -> int32:
    let waiting = spawn(time.sleep(time.milliseconds(100000)))
    let other = spawn(child(value))
    let _ = await waiting
    return await other

async fn main() -> Result[None, WorkerError]:
    let failed = try worker.spawn(entry, 5)
    match await worker.join(failed):
        Ok(value) => print(value)
        Err(error) => print(error.reason)
    await time.sleep(time.milliseconds(1))
    return Ok(None)
"""
    result = run(build(tmp_path, source))
    assert result.stderr == "worker trapped: Runtime error: list.get: index 5 out of range for length 1\n"
    assert (result.returncode, result.stdout) == (0, "Trapped\n")
    run_with_tsan(tmp_path, result.stdout, stderr=result.stderr)


def test_a_trap_in_the_initializer_of_a_module(tmp_path: Path) -> None:
    source = """fn first_line() -> string:
    let line = input()
    assert(line not in ['second'])
    return line

let line = first_line()

fn entry(value: None) -> string:
    return line

async fn main() -> Result[None, WorkerError]:
    print(line)
    print(await worker.join(try worker.spawn(entry, None)))
    print(try await worker.join(try worker.spawn(entry, None)))
    return Ok(None)
"""
    message = "assertion failed: assert(line not in ['second'])\n  --> program.sl:6:5"
    result = run(build(tmp_path, source), stdin="first\nsecond\nthird\n")
    assert result.stderr == f"worker trapped: {message}\n"
    trapped = f"Err(WorkerError {{ reason: Trapped, message: {message} }})"
    assert (result.returncode, result.stdout) == (0, f"first\n{trapped}\nthird\n")


def test_an_assertion_shows_its_values_and_gives_stdout_back(tmp_path: Path) -> None:
    source = """fn entry(value: int32) -> int32:
    assert value == 6
    return 1

async fn main() -> Result[None, WorkerError]:
    let _ = await worker.join(try worker.spawn(entry, 5))
    print('after')
    return Ok(None)
"""
    result = run(build(tmp_path, source))
    assert (result.returncode, result.stdout) == (0, "after\n")
    assert "assertion failed" in result.stderr and "5" in result.stderr and "6" in result.stderr


def test_a_trap_inside_the_report_of_an_assertion_gives_stdout_back(tmp_path: Path) -> None:
    source = """class Broken:
    n: int32

    pub fn new(self, n: int32) -> None:
        self.n = n

    pub fn equals(self, other: Broken) -> bool:
        return false

    pub fn to_string(self) -> string:
        LINE
        return `{[1].get(self.n)}`

fn entry(value: int32) -> int32:
    assert Broken(value) == Broken(value)
    return 1

async fn main() -> Result[None, WorkerError]:
    let _ = await worker.join(try worker.spawn(entry, 5))
    print('after')
    return Ok(None)
"""
    for line in ("let n = self.n", "assert self.n == 6"):
        result = run(build(tmp_path, source.replace("LINE", line)))
        assert (result.returncode, result.stdout) == (0, "after\n"), result.stderr
        assert result.stderr.count("worker trapped: ") == 1


def test_a_trap_in_the_main_thread_ends_the_process(tmp_path: Path) -> None:
    source = """fn endless(value: int32) -> int32:
    loop true:
        value += 0
    return value

fn main() -> Result[None, WorkerError]:
    let _ = try worker.spawn(endless, 5)
    print([1].get(5))
    return Ok(None)
"""
    result = run(build(tmp_path, source))
    assert (result.returncode, result.stdout) == (1, "")
    message = "Runtime error: list.get: index 5 out of range for length 1"
    assert result.stderr == f"{message}\n  --> program.sl:11:15\n"


def test_a_division_by_zero_in_the_main_thread_still_ends_it_with_a_signal(tmp_path: Path) -> None:
    source = """fn main():
    let zero = 0
    print(1 % zero)
"""
    assert run(build(tmp_path, source)).returncode < 0


def test_the_program_waits_for_its_workers(tmp_path: Path) -> None:
    source = """import std.files.io as io
import std.chrono.time as time

async fn slow(name: string) -> list[string]:
    await time.sleep(time.milliseconds(20))
    print(name)
    return [name]

async fn parent(name: string) -> string:
    let _ = worker.spawn(slow, `{name} of a worker`)
    return name

fn main() -> Result[None, WorkerError]:
    let kept = try worker.spawn(slow, 'kept')
    print('main')
    return Ok(None)
"""
    run_everywhere(tmp_path, source, "main\nkept\n")
    nested = source.replace("let kept = try worker.spawn(slow, 'kept')", "let kept = try worker.spawn(parent, 'child')")
    run_everywhere(tmp_path, nested, "main\nchild of a worker\n")


def test_a_join_waits_for_the_workers_of_the_worker(tmp_path: Path) -> None:
    source = """import std.files.io as io
import std.chrono.time as time

async fn slow(name: string) -> None:
    await time.sleep(time.milliseconds(20))
    print(name)

fn parent(name: string) -> Result[string, WorkerError]:
    let _ = try worker.spawn(slow, name)
    return Ok(name)

async fn main() -> Result[None, WorkerError]:
    print(try await worker.join(try worker.spawn(parent, 'grandchild')))
    return Ok(None)
"""
    run_everywhere(tmp_path, source, "grandchild\ngrandchild\n")


def test_several_tasks_join_one_worker_and_share_the_result(tmp_path: Path) -> None:
    source = """import std.files.io as io
import std.chrono.time as time

async fn slow(name: string) -> list[string]:
    await time.sleep(time.milliseconds(20))
    return [name]

async fn wait(started: Worker[list[string]], name: string) -> Result[None, WorkerError]:
    let got = try await worker.join(started)
    got.append(name)
    print(got)
    return Ok(None)

async fn main() -> Result[None, WorkerError]:
    let started = try worker.spawn(slow, 'x')
    let first = spawn(wait(started, 'first'))
    let second = spawn(wait(started, 'second'))
    let gone = spawn(worker.join(started))
    await time.sleep(time.milliseconds(1))
    cancel(gone)
    try await first
    try await second
    print(try await worker.join(started))
    return Ok(None)
"""
    expected = "[x, second]\n[x, second, first]\n[x, second, first]\n"
    run_everywhere(tmp_path, source, expected)


def test_cancel_reaches_an_async_entry_and_its_tasks(tmp_path: Path) -> None:
    source = """import std.files.io as io
import std.chrono.time as time

async fn child(name: string) -> None:
    try:
        await time.sleep(time.milliseconds(100000))
    finally:
        print(`{name} cleaned`)

async fn entry(name: string) -> string:
    let task = spawn(child(name))
    try:
        await task
    finally:
        print('entry cleaned')
    return 'done'

fn quick(value: int32) -> int32:
    return value

async fn main() -> Result[None, WorkerError]:
    let started = try worker.spawn(entry, 'child')
    await time.sleep(time.milliseconds(20))
    worker.cancel(started)
    worker.cancel(started)
    print(await worker.join(started))
    let early = try worker.spawn(entry, 'early')
    worker.cancel(early)
    match await worker.join(early):
        Ok(_) => print('not cancelled')
        Err(error) => print(error.reason)
    let plain = try worker.spawn(quick, 5)
    worker.cancel(plain)
    print(try await worker.join(plain))
    worker.cancel(plain)
    return Ok(None)
"""
    cancelled = "Err(WorkerError { reason: Cancelled, message: join: the worker was cancelled })\n"
    binary = build(tmp_path, source)
    result = run(binary)
    lines = result.stdout.splitlines()
    assert sorted(lines[:2]) == ["child cleaned", "entry cleaned"], result.stderr
    assert result.stdout.count(cancelled) == 1 and lines[-2:] == ["Cancelled", "5"]
    assert (result.returncode, result.stderr) == (0, "")
    require_asan()
    assert run(asan_binary(tmp_path, tmp_path / "build/program.ll")).stdout == result.stdout
    run_with_tsan(tmp_path, result.stdout)


def test_cancel_reaches_the_tasks_that_an_entry_left_behind(tmp_path: Path) -> None:
    source = """import std.files.io as io
import std.chrono.time as time

async fn endless() -> None:
    try:
        loop:
            await time.sleep(time.milliseconds(1))
    finally:
        print('stopped')

async fn entry(value: int32) -> int32:
    let _ = spawn(endless())
    return value

async fn main() -> Result[None, WorkerError]:
    let started = try worker.spawn(entry, 5)
    await time.sleep(time.milliseconds(100))
    worker.cancel(started)
    print(await worker.join(started))
    return Ok(None)
"""
    run_everywhere(tmp_path, source, "stopped\nOk(5)\n")


def test_cancel_reaches_a_worker_whose_waits_all_finish_at_once(tmp_path: Path) -> None:
    source = """import std.files.io as io
import std.chrono.time as time

async fn busy(name: string) -> Result[None, WorkerError]:
    let (tx, rx) = try worker.channel[int32](2)
    try:
        loop true:
            try await worker.send(tx, 1)
            let _ = try await worker.recv(rx)
    finally:
        print(name)
    return Ok(None)

async fn main() -> Result[None, WorkerError]:
    let started = try worker.spawn(busy, 'stopped')
    await time.sleep(time.milliseconds(20))
    worker.cancel(started)
    match await worker.join(started):
        Ok(_) => print('not cancelled')
        Err(error) => print(error.reason)
    return Ok(None)
"""
    run_everywhere(tmp_path, source, "stopped\nCancelled\n")


def test_a_cancelled_main_cancels_its_workers(tmp_path: Path) -> None:
    source = """import std.files.io as io
import std.chrono.time as time

async fn endless(name: string) -> None:
    try:
        await time.sleep(time.milliseconds(100000))
    finally:
        print(name)

async fn never(value: int32) -> int32:
    await time.sleep(time.milliseconds(100000))
    return value

async fn main() -> Result[None, WorkerError]:
    let _ = try worker.spawn(endless, 'stopped')
    let task = spawn(never(1))
    await time.sleep(time.milliseconds(20))
    cancel(task)
    print(await task)
    return Ok(None)
"""
    run_everywhere(tmp_path, source, "stopped\n", status=1, stderr="cancelled\n")


def test_process_exit_does_not_wait(tmp_path: Path) -> None:
    source = """import std.system.process as process

fn endless(value: int32) -> int32:
    loop true:
        value += 0
    return value

fn leave(value: int32) -> int32:
    process.exit(value)
    return value

fn main() -> Result[None, WorkerError]:
    let _ = try worker.spawn(endless, 5)
    let _ = try worker.spawn(endless, 6)
    let _ = try worker.spawn(leave, 7)
    return Ok(None)
"""
    assert run(build(tmp_path, source)).returncode == 7


def test_a_deadlock_inside_a_worker_is_a_trap(tmp_path: Path) -> None:
    source = """async fn entry(value: int32) -> int32:
    let tasks: list[Task[int32]] = []
    let first = spawn(wait(tasks))
    tasks.append(first)
    return await first

async fn wait(tasks: list[Task[int32]]) -> int32:
    return await tasks.get(0)

async fn main() -> Result[None, WorkerError]:
    print(await worker.join(try worker.spawn(entry, 5)))
    return Ok(None)
"""
    result = run(build(tmp_path, source))
    assert result.stderr == "worker trapped: deadlock: all tasks are waiting\n"
    assert result.returncode == 0 and "reason: Trapped" in result.stdout


def test_the_error_of_main_names_the_worker(tmp_path: Path) -> None:
    source = """fn entry(value: int32) -> int32:
    return [1].get(value)

async fn main() -> Result[None, WorkerError]:
    print(try await worker.join(try worker.spawn(entry, 5)))
    return Ok(None)
"""
    result = run(build(tmp_path, source))
    message = "Runtime error: list.get: index 5 out of range for length 1"
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr == f"worker trapped: {message}\nworker error [Trapped]: {message}\n"


def _c_program(tmp_path: Path, library: Path, driver: str, kind: str) -> Path:
    """Build a Sigil library and a C program that calls it."""
    build_dir = tmp_path / "build"
    # The harness has a runtime for programs only: a library needs position-independent code.
    command = [*compiler_command(legacy=True), str(library), "--build-dir", str(build_dir), f"--emit={kind}"]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=60)
    assert result.returncode == 0, result.stderr
    source = tmp_path / "driver.c"
    source.write_text(driver)
    binary = tmp_path / "driver"
    link = [f"-L{build_dir}", "-ljobs", f"-Wl,-rpath,{build_dir}", "-lm", "-luv", "-pthread"]
    subprocess.run(["cc", str(source), "-o", str(binary), *link], check=True, timeout=60)
    return binary


@pytest.mark.parametrize("kind", ["staticlib", "shared"])
def test_a_library_starts_workers_in_a_c_program(tmp_path: Path, kind: str) -> None:
    library = tmp_path / "jobs.sl"
    library.write_text(
        """import std.concurrent.worker as worker

let greeting: string = 'hello'

fn show(name: string) -> None:
    print(`{greeting} from {name}`)

extern 'C' fn start(count: int32) -> int32:
    match worker.spawn(show, `worker {count}`):
        Ok(_) => print('started')
        Err(error) => print(error.reason)
    return count
"""
    )
    driver = "int start(int);\nint main(void) { return start(3) - 3; }\n"
    finished = run(_c_program(tmp_path, library, driver, kind))
    assert (finished.returncode, sorted(finished.stdout.splitlines())) == (0, ["hello from worker 3", "started"])


def test_each_thread_of_a_c_program_has_the_variables_of_a_library(tmp_path: Path) -> None:
    library = tmp_path / "jobs.sl"
    library.write_text(
        """import std.concurrent.worker as worker

let names: list[string] = ['a', 'b']

fn show(name: string) -> None:
    print(name)

extern 'C' fn start(count: int32) -> int32:
    names.append(`c{count}`)
    match worker.spawn(show, names.get(2)):
        Ok(_) => print('started')
        Err(error) => print(error.reason)
    return int32(len(names))
"""
    )
    driver = """#include <pthread.h>
int start(int);
static void *second(void *result) { *(int *)result = start(2); return NULL; }
int main(void) {
    int own = start(1), other = 0;
    pthread_t thread;
    if (pthread_create(&thread, NULL, second, &other) != 0 || pthread_join(thread, NULL) != 0) return 1;
    return own == 3 && other == 3 ? 0 : 2;
}
"""
    finished = run(_c_program(tmp_path, library, driver, "shared"))
    assert (finished.returncode, sorted(finished.stdout.splitlines())) == (0, ["c1", "c2", "started", "started"])


def test_a_worker_starts_no_worker_from_the_initializer_of_a_module(tmp_path: Path) -> None:
    source = """fn double(values: list[int32]) -> int32:
    return int32(len(values)) * 2

let first: Result[Worker[int32], WorkerError] = worker.spawn(double, [1, 2])

fn show(value: None) -> None:
    match first:
        Ok(_) => print('started')
        Err(error) => print(`{error.reason}: {error.message}`)

async fn main() -> Result[None, WorkerError]:
    print(try await worker.join(try first))
    try await worker.join(try worker.spawn(show, None))
    return Ok(None)
"""
    message = "InvalidArgument: spawn: a worker cannot start another one while it initializes its modules"
    run_everywhere(tmp_path, source, f"4\n{message}\n")


# Starts workers that wait until all have started, and counts how each one ends.
CROWD = """import std.files.io as io
import std.chrono.time as time

async fn wait(value: int32) -> int32:
    await time.sleep(time.milliseconds(300))
    return value

async fn main() -> Result[None, WorkerError]:
    let started: list[Worker[int32]] = []
    let refused: list[string] = []
    for n in 0..COUNT:
        match worker.spawn(wait, 1):
            Ok(one) => started.append(one)
            Err(error) => refused.append(`{error.reason}`)
    let good = 0
    let trapped = 0
    for one in started:
        match await worker.join(one):
            Ok(value) => good := good + value
            Err(error) => trapped := trapped + 1
    print(good > 0)
    print(good + trapped + int32(len(refused)) == COUNT)
    print(trapped > 0)
    for code in refused:
        print(code)
    return Ok(None)
"""


def test_workers_without_file_descriptors_trap_with_a_message(tmp_path: Path) -> None:
    result = run_limited(build(tmp_path, CROWD.replace("COUNT", "40")), resource.RLIMIT_NOFILE, 64)
    assert (result.returncode, result.stdout.splitlines()[:3]) == (0, ["true", "true", "true"]), result.stderr
    lines = set(result.stderr.splitlines())
    assert lines == {"worker trapped: cannot open an event loop: too many open files"}


def test_spawn_reports_that_main_has_no_event_loop(tmp_path: Path) -> None:
    result = run_limited(build(tmp_path, CROWD.replace("COUNT", "2")), resource.RLIMIT_NOFILE, 4)
    assert result.stdout.splitlines()[-2:] == ["Other { errno: 24 }"] * 2, result.stderr


def test_spawn_reports_that_a_worker_has_no_stack(tmp_path: Path) -> None:
    # `main` needs less than 2 MiB, and the stack of a worker 8, so no thread starts.
    result = run_limited(build(tmp_path, CROWD.replace("COUNT", "2")), resource.RLIMIT_DATA, 6 << 20)
    assert (result.returncode, result.stdout.splitlines()[-2:]) == (0, ["Other { errno: 12 }"] * 2), result.stderr


def test_workers_that_use_all_the_memory_end_with_a_message(tmp_path: Path) -> None:
    result = run_limited(build(tmp_path, CROWD.replace("COUNT", "100")), resource.RLIMIT_AS, 400 << 20)
    if result.returncode == -signal.SIGABRT:
        # The order of the threads decides which allocation is the first to fail. A small one ends the program.
        assert "Runtime error: out of memory" in result.stderr.splitlines()
        return
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    # ENOMEM from the memory of the stack, or EAGAIN from the thread.
    assert lines[:2] == ["true", "true"] and set() < set(lines[3:]) <= {"Other { errno: 11 }", "Other { errno: 12 }"}


@pytest.mark.skipif(os.geteuid() == 0, reason="the limit does not hold for root")
def test_spawn_reports_that_no_thread_can_start(tmp_path: Path) -> None:
    result = run_limited(build(tmp_path, CROWD.replace("COUNT", "2")), resource.RLIMIT_NPROC, 1)
    assert (result.returncode, result.stdout.splitlines()[-2:]) == (0, ["Other { errno: 11 }"] * 2), result.stderr
