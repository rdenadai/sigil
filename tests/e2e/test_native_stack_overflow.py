"""A stack overflow says so, after the output that the program printed, and ends the program with the same signal.

docs/examples/04-expert/21f-workers.sl and docs/examples/04-expert/28-c-ffi.sl
"""

from __future__ import annotations

import signal
import subprocess
import sys
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, ROOT, asan_binary, compile_program, require_asan, run_program

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
    pytest.mark.skipif(sys.platform != "linux", reason="the bounds of the main stack come from Linux"),
]

MESSAGE = "Runtime error: stack overflow\n"
ON_A_FIBER = "Runtime error: stack overflow in a Task, a generator or a worker\n"
DEEP = "fn deep(n: int32) -> int32:\n    return 1 + deep(n + 1)\n\n"

PROGRAMS = {
    "main": ("fn main() -> None:\n    print('before')\n    print(deep(0))\n", MESSAGE),
    "text": (
        "class Ring:\n    pub next: Option[Ring] = None\n\n    pub fn to_string(self) -> string:\n"
        "        return match self.next:\n            other: Ring => `<{other}>`\n            None => 'end'\n\n"
        "fn main() -> None:\n    let ring = Ring()\n    ring.next := ring\n    print('before')\n    print(ring)\n",
        MESSAGE,
    ),
    "contract": (
        "fn half(n: int32) -> int32:\n    requires deep(n) > 0\n    return n // 2\n\n"
        "fn main() -> None:\n    print('before')\n    print(half(0))\n",
        MESSAGE + "inside contract: requires deep(n) > 0\n  --> program.sl:5:5\n",
    ),
    "task": (
        "async fn work() -> int32:\n    return deep(0)\n\n"
        "async fn main() -> None:\n    print('before')\n    print(await work())\n",
        ON_A_FIBER,
    ),
    "generator": (
        "fn items() -> Iterator[int32]:\n    yield deep(0)\n\n"
        "fn main() -> None:\n    print('before')\n    print(to_list(items()))\n",
        ON_A_FIBER,
    ),
    "main-beside-a-generator": (
        "fn items() -> Iterator[int32]:\n    yield 1\n\n"
        "fn main() -> None:\n    print(to_list(items()))\n    print('before')\n    print(deep(0))\n",
        MESSAGE,
    ),
}


@pytest.mark.parametrize("program", PROGRAMS)
def test_a_stack_overflow_is_explained_after_the_output(tmp_path: Path, program: str) -> None:
    source, message = PROGRAMS[program]
    result = run_program(tmp_path, DEEP + source, capture_native_output=True)

    assert (result.returncode, result.stderr) == (-signal.SIGSEGV, message)
    assert result.stdout.endswith("before\n") and result.stdout.count("before") == 1


def test_an_overflow_in_a_worker_ends_the_program(tmp_path: Path) -> None:
    source = (
        "import std.concurrent.worker as worker\nfrom std.concurrent.worker import WorkerError\n\n"
        + DEEP
        + "fn main() -> Result[None, WorkerError]:\n"
        "    print('before')\n    let _ = try worker.spawn(deep, 1)\n    return Ok(None)\n"
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stdout, result.stderr) == (-signal.SIGSEGV, "before\n", ON_A_FIBER)


def test_an_optimized_program_keeps_the_report(tmp_path: Path) -> None:
    # The list keeps the call from becoming a loop.
    source = (
        "fn deep(items: list[int64]) -> int64:\n    let more: list[int64] = [items.get(0) + 1]\n    let below = deep(more)\n"
        "    return below + more.get(0)\n\nfn main() -> None:\n    print('before')\n    print(deep([1]))\n"
    )
    result = run_program(tmp_path, source, capture_native_output=True, optimize=True)
    assert (result.returncode, result.stdout, result.stderr) == (-signal.SIGSEGV, "before\n", MESSAGE)


C_FAULTS = """#include <signal.h>
#include <stdint.h>
#include <unistd.h>
void read_null(int32_t at) { *(volatile char *)(intptr_t)at; }
void send_signal(int32_t number) { raise(number); }
static void own(int number) { (void)number; (void)!write(2, "own handler\\n", 12); _exit(7); }
void install(int32_t number) {
    static char memory[65536];
    sigaltstack(&(stack_t){.ss_sp = memory, .ss_size = sizeof(memory)}, 0);
    sigaction(number, &(struct sigaction){.sa_handler = own, .sa_flags = SA_ONSTACK}, 0);
}
"""
OTHER_FAULTS = {
    "bad-pointer": ("read_null(16)", -signal.SIGSEGV, ""),
    "sent": ("send_signal(11)", -signal.SIGSEGV, ""),
    "own-handler": ("install(11)\n        print(deep(0))", 7, "own handler\n"),
}


@pytest.mark.parametrize("fault", OTHER_FAULTS)
def test_other_faults_and_other_handlers_are_left_alone(tmp_path: Path, fault: str) -> None:
    call, status, message = OTHER_FAULTS[fault]
    (tmp_path / "faults.c").write_text(C_FAULTS)
    subprocess.run(["cc", "-c", "faults.c", "-o", "faults.o"], cwd=tmp_path, check=True, timeout=60)
    subprocess.run(["ar", "rcs", "libfaults.a", "faults.o"], cwd=tmp_path, check=True, timeout=60)
    program = tmp_path / "program.sl"
    imports = "".join(f"extern 'C' fn {name}(n: int32) -> None\n" for name in ("read_null", "send_signal", "install"))
    program.write_text(f"{imports}\n{DEEP}fn main() -> None:\n    print('before')\n    unsafe:\n        {call}\n")
    built = compile_program(program, tmp_path / "build", "--link-lib=faults", f"--link-search={tmp_path}")
    assert built.returncode == 0, built.stderr

    result = subprocess.run([str(tmp_path / "build/program")], capture_output=True, text=True, check=False, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (status, "", message)


def test_address_sanitizer_keeps_its_report(tmp_path: Path) -> None:
    require_asan()
    assert run_program(tmp_path, DEEP + PROGRAMS["main"][0], capture_native_output=True).returncode == -signal.SIGSEGV
    binary = asan_binary(tmp_path, tmp_path / "build/program.ll")
    result = subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=120)
    assert "AddressSanitizer: stack-overflow" in result.stderr
    assert MESSAGE not in result.stderr


# The fault comes while a thread holds the lock of stdout: this one, or another that never gives it back.
LOCKED = """#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
void sigil_stack_watch(void);
static volatile int sink;
static int deep(int n) { volatile char frame[4096]; frame[n % 4096] = 1; return deep(n + 1) + frame[sink]; }
static pthread_barrier_t ready;
static void *hold(void *unused) {
    (void)unused;
    flockfile(stdout);
    pthread_barrier_wait(&ready);
    pause();
    return NULL;
}
int main(int argc, char **argv) {
    (void)argc;
    sigil_stack_watch();
    printf("before\\n");
    if (strcmp(argv[1], "other") == 0) {
        pthread_t thread;
        pthread_barrier_init(&ready, NULL, 2);
        pthread_create(&thread, NULL, hold, NULL);
        pthread_barrier_wait(&ready);
    } else flockfile(stdout);
    return deep(0);
}
"""


@pytest.mark.parametrize(("holder", "output"), [("this", "before\n"), ("other", "")])
def test_a_held_lock_of_stdout_does_not_hang_the_report(tmp_path: Path, holder: str, output: str) -> None:
    (tmp_path / "locked.c").write_text(LOCKED)
    sources = [str(path) for path in sorted((ROOT / "src/runtime").glob("*.c"))]
    command = ["cc", "-std=gnu11", "-w", "locked.c", *sources, "-lm", "-lpthread", "-o", "locked"]
    subprocess.run(command, cwd=tmp_path, check=True, timeout=120)
    result = subprocess.run([str(tmp_path / "locked"), holder], capture_output=True, text=True, check=False, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (-signal.SIGSEGV, output, MESSAGE)


def test_a_closed_output_does_not_change_the_signal(tmp_path: Path) -> None:
    run_program(tmp_path, DEEP + PROGRAMS["main"][0], capture_native_output=True)
    program = subprocess.Popen([str(tmp_path / "build/program")], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert program.stdout is not None and program.stderr is not None
    program.stdout.close()
    error = program.stderr.read()
    program.stderr.close()
    assert (program.wait(timeout=30), error.decode()) == (-signal.SIGSEGV, MESSAGE)
