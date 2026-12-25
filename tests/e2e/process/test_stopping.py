"""How a service stops: the two signals, and the limit for what is left.

Coverage program: docs/examples/04-expert/21j-stopping-a-service.sl.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import ASAN_OPTIONS, E2E_SKIP, asan_binary, compile_program, require_asan, tsan_binary
from tests.e2e.tasks.c_harness import require_tsan, run_until_started, tsan_environment

pytestmark = [pytest.mark.e2e, E2E_SKIP]

IMPORTS = """import std.network.net as net
import std.system.process as process
import std.chrono.time as time
import std.concurrent.worker as worker
from std.network.net import NetError, TcpListener, TcpStream
from std.concurrent.worker import WorkerError

"""
SPIN = """fn spin(start: int32) -> int64:
    let number = int64(start)
    loop:
        number := (number * 31 + 7) % 1000003
    return number

"""
OVER = "finish_within: the time is over; cancelled {}\n"
STILL_RUNS = "finish_within: something still runs one second later; the program ends now\n"


def build(tmp_path: Path, source: str) -> Path:
    program = tmp_path / "program.sl"
    program.write_text(IMPORTS + source)
    result = compile_program(program, tmp_path / "build")
    assert result.returncode == 0, result.stderr
    return tmp_path / "build/program"


def catches(process: subprocess.Popen[str], number: int) -> bool:
    for line in Path(f"/proc/{process.pid}/status").read_text().splitlines():
        if line.startswith("SigCgt:"):
            return bool(int(line.split()[1], 16) >> (number - 1) & 1)
    return False


def run(
    command: list[str], *numbers: int, environment: dict[str, str] | None = None, pause: float = 0.3
) -> tuple[int, str, str]:
    """Run a program, and send it the signals once it has asked for them."""
    process = subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=environment
    )
    try:
        for index, number in enumerate(numbers):
            deadline = time.monotonic() + 20
            while index == 0 and not catches(process, number):
                if process.poll() is not None:
                    output, errors = process.communicate(timeout=5)
                    return process.returncode, output, errors
                assert time.monotonic() < deadline
                time.sleep(0.01)
            time.sleep(pause)
            process.send_signal(number)
        output, errors = process.communicate(timeout=30)
    finally:
        process.kill()
    return process.returncode, output, errors


def run_everywhere(tmp_path: Path, source: str, *numbers: int, expected: tuple[int, str, str]) -> None:
    """Expect the same natively, under AddressSanitizer with leaks, and under ThreadSanitizer."""
    assert run([str(build(tmp_path, source))], *numbers) == expected
    require_asan()
    program_ll = tmp_path / "build/program.ll"
    environment = {**os.environ, "ASAN_OPTIONS": ASAN_OPTIONS}
    assert run([str(asan_binary(tmp_path, program_ll))], *numbers, environment=environment) == expected
    require_tsan()
    environment = tsan_environment(tmp_path)
    # Its own wait at the end would be the second that finish_within leaves.
    environment["TSAN_OPTIONS"] += ":atexit_sleep_ms=0"
    command = [str(tsan_binary(tmp_path, program_ll))]
    assert run_until_started(lambda: run(command, *numbers, environment=environment)) == expected


SERVICE = """async fn answer(client: TcpStream) -> Result[None, NetError]:
    try:
        let data = (try await net.read(client, 100)) ?? []
        await time.sleep(time.milliseconds(800))
        try await net.write(client, data)
        return await net.close(client)
    finally:
        print('client done')

async fn serve(server: TcpListener) -> Result[None, NetError]:
    loop:
        let _ = spawn(answer(try await net.accept(server)))

async fn ask(port: int32) -> Result[int32, NetError]:
    let client = try await net.connect('127.0.0.1', port)
    try await net.write(client, [byte(42)])
    return Ok(int32(((try await net.read(client, 100)) ?? []).get(0)))

async fn main() -> Result[None, NetError]:
    let server = try await net.listen('127.0.0.1', 0)
    let _ = spawn(serve(server))
    let asked = spawn(ask(net.port(server)))
    # Two Tasks wait, and a third one gives up.
    let other = spawn(process.wait_for_stop())
    let given_up = await time.timeout(process.wait_for_stop(), time.milliseconds(1))
    print(await process.wait_for_stop())
    net.stop(server)
    process.finish_within(time.milliseconds(LIMIT))
    print((await other, await process.wait_for_stop()))
    print(try await asked)
    return Ok(None)
"""


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGINT])
def test_a_service_finishes_what_it_has(tmp_path: Path, number: int) -> None:
    number = int(number)
    source = SERVICE.replace("LIMIT", "20000")
    expected = (0, f"{number}\n({number}, {number})\n42\nclient done\n", "")
    run_everywhere(tmp_path, source, number, expected=expected)


def test_the_limit_cancels_what_is_left(tmp_path: Path) -> None:
    source = SERVICE.replace("LIMIT", "100")
    # `main`, the client, and the Task that answers it.
    expected = (1, "15\n(15, 15)\nclient done\n", OVER.format("3 Tasks"))
    run_everywhere(tmp_path, source, signal.SIGTERM, expected=expected)


def test_one_signal_wakes_every_worker(tmp_path: Path) -> None:
    source = """async fn work(pause: int32) -> int32:
    let number = await process.wait_for_stop()
    process.finish_within(time.milliseconds(300))
    try:
        await time.sleep(time.seconds(pause))
    finally:
        print(`cleaned {pause}`)
    return number

async fn main() -> Result[None, WorkerError]:
    let quick = try worker.spawn(work, 0)
    let slow = try worker.spawn(work, 60)
    let _ = await process.wait_for_stop()
    print(await worker.join(quick))
    print(await worker.join(slow))
    return Ok(None)
"""
    expected = (
        1,
        "cleaned 0\nOk(15)\ncleaned 60\nErr(WorkerError { reason: Cancelled, message: join: the worker was cancelled })\n",
        OVER.format("1 Task"),
    )
    # A worker that waits only after the signal does not wait.
    run_everywhere(tmp_path, source, signal.SIGTERM, expected=expected)


def test_a_second_signal_ends_a_program_that_computes(tmp_path: Path) -> None:
    source = f"""{SPIN}async fn main() -> None:
    let _ = process.wait_for_stop()
    print(spin(1))
"""
    binary = str(build(tmp_path, source))
    assert run([binary], signal.SIGINT, signal.SIGINT) == (-signal.SIGINT, "", "")
    assert run([binary], signal.SIGTERM, signal.SIGINT) == (-signal.SIGINT, "", "")


def test_a_signal_ends_a_program_that_does_not_ask(tmp_path: Path) -> None:
    source = """async fn main() -> None:
    try:
        let _ = await process.run('kill', ['-TERM', `{process.id()}`])
        await time.sleep(time.seconds(60))
    finally:
        print('not reached')
"""
    assert run([str(build(tmp_path, source))]) == (-signal.SIGTERM, "", "")


def test_an_ignored_signal_stays_ignored_and_children_have_the_usual_ones(tmp_path: Path) -> None:
    source = """async fn main() -> None:
    let stop = process.wait_for_stop()
    let _ = await process.run('sh', ['-c', 'kill -INT $PPID; sleep 0.2'])
    # The default of SIGTERM ends the child, although this program catches it.
    let child = await process.run('sh', ['-c', 'kill -TERM $$; echo alive'])
    print(match child:
        Ok(ended) => ended.status.signal ?? 0
        Err(_) => -1)
    let _ = await process.run('sh', ['-c', 'kill -TERM $PPID'])
    print(await stop)
"""
    source = source.replace(
        "    print(match child:\n        Ok(ended) => ended.status.signal ?? 0\n        Err(_) => -1)\n",
        "    let number = match child:\n        Ok(ended) => ended.status.signal ?? 0\n        Err(_) => -1\n"
        "    print(number)\n",
    )
    binary = str(build(tmp_path, source))
    assert run(["sh", "-c", f"trap '' INT; exec '{binary}'"]) == (0, "15\n15\n", "")


@pytest.mark.parametrize("is_async", [False, True], ids=["sync-main", "async-main"])
def test_the_limit_holds_for_workers_after_main(tmp_path: Path, is_async: bool) -> None:
    source = f"""async fn slow(number: int32) -> None:
    try:
        await time.sleep(time.seconds(60))
    finally:
        print('cleaned')

{"async " if is_async else ""}fn main() -> Result[None, WorkerError]:
    let _ = try worker.spawn(slow, 1)
    let _ = try worker.spawn(slow, 2)
    process.finish_within(time.seconds(60))
    process.finish_within(time.milliseconds(300))
    # A later limit changes nothing.
    process.finish_within(time.seconds(60))
    return Ok(None)
"""
    run_everywhere(tmp_path, source, expected=(1, "cleaned\ncleaned\n", OVER.format("2 workers")))


@pytest.mark.parametrize("place", ["main", "worker"])
def test_work_without_an_await_cannot_hold_the_program(tmp_path: Path, place: str) -> None:
    held = "print(spin(1))" if place == "main" else "let _ = try worker.spawn(spin, 1)"
    source = f"""{SPIN}async fn main() -> Result[None, WorkerError]:
    print('before')
    process.finish_within(time.milliseconds(100))
    {held}
    return Ok(None)
"""
    cancelled = "" if place == "main" else OVER.format("1 worker")
    assert run([str(build(tmp_path, source))]) == (1, "before\n", cancelled + STILL_RUNS)


def test_an_output_that_nobody_reads_cannot_hold_the_program(tmp_path: Path) -> None:
    source = """async fn main() -> None:
    process.finish_within(time.milliseconds(100))
    loop:
        print('a line of the output that fills the pipe')
"""
    binary = build(tmp_path, source)
    with subprocess.Popen([str(binary)], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        try:
            assert process.wait(timeout=20) == 1
        finally:
            process.kill()


def test_a_failure_of_main_keeps_its_message_and_status(tmp_path: Path) -> None:
    source = """async fn slow() -> None:
    await time.sleep(time.seconds(60))

async fn main() -> Result[None, NetError]:
    let _ = spawn(slow())
    process.finish_within(time.milliseconds(100))
    let _ = try await net.connect('127.0.0.1', 0)
    return Ok(None)
"""
    status, output, errors = run([str(build(tmp_path, source))])
    assert (status, output) == (1, "")
    assert errors.startswith(OVER.format("1 Task") + "net error [InvalidArgument]:")


def test_a_worker_that_waits_for_the_end_can_trap(tmp_path: Path) -> None:
    """Its listeners close with it, and what waits for the signal is none of them."""
    source = """async fn work(number: int64) -> Result[None, NetError]:
    let server = try await net.listen('127.0.0.1', 0)
    let _ = spawn(process.wait_for_stop())
    let accepting = spawn(net.accept(server))
    await time.sleep(time.milliseconds(20))
    print([1].get(number))
    let _ = try await accepting
    return Ok(None)

async fn main() -> Result[None, WorkerError]:
    match await worker.join(try worker.spawn(work, 1)):
        Ok(_) => print('no trap')
        Err(error) => print(error.reason)
    return Ok(None)
"""
    status, output, errors = run([str(build(tmp_path, source))])
    assert (status, output) == (0, "Trapped\n"), errors
