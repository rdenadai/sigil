"""`sigil test --sanitize=address` finds invalid memory accesses and leaks of the Sigil code and of the C code.

Coverage programs: docs/examples/04-expert/28-c-ffi.sl and docs/examples/02-intermediate/20-tests.sl
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import compiler_command, E2E_SKIP, ROOT, compile_program, require_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

C_CODE = """#include <stdint.h>
#include <stdlib.h>

int32_t past(int32_t index) {
    volatile int32_t *numbers = malloc(3 * sizeof(int32_t));
    numbers[2] = 7;
    int32_t value = numbers[index];
    free((void *)numbers);
    return value;
}

void leak(void) {
    *(volatile char *)malloc(100) = 1;
}

int32_t shift(int32_t count) {
    return 1 << count;
}
"""
PROGRAM = """from std.language.testing import allow_cycles

extern 'C' fn malloc(size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn past(index: int32) -> int32
extern 'C' fn leak() -> None
extern 'C' fn shift(count: int32) -> int32

class Person:
    pub friends: list[Person] = []

fn pair() -> None:
    let ana = Person()
    let rui = Person()
    ana.friends.append(rui)
    rui.friends.append(ana)

test 'correct':
    unsafe:
        assert_eq(past(2), 7)
        assert_eq(shift(3), 8)

test 'freed':
    unsafe:
        let numbers = ptr[int32](malloc(16))
        numbers.write(7)
        free(ptr[byte](numbers))
        print(numbers.read())

test 'past the end':
    unsafe:
        print(past(3))

test 'leak':
    unsafe:
        leak()

test 'shift':
    unsafe:
        print(shift(40))

test 'cycle':
    pair()

test 'allowed cycle':
    allow_cycles()
    pair()

test 'cycle and leak':
    pair()
    unsafe:
        leak()

test 'assertion':
    assert_eq(1, 2)

test 'property'(index: int32):
    if index >= 0:
        unsafe:
            print(past(min(index, 3)))
"""
# The exit status of each test, and the report that its stderr has.
EXPECTED = {
    "correct": (0, ""),
    "freed": (99, "AddressSanitizer: heap-use-after-free"),
    "past the end": (99, "first.c:7 in past"),
    "leak": (99, "SUMMARY: AddressSanitizer: 100 byte(s) leaked in 1 allocation(s)."),
    "shift": (99, "first.c:17:14: runtime error: shift exponent 40 is too large"),
    "cycle": (1, "2 objects are left that nothing can reach: 2 Person"),
    "allowed cycle": (0, ""),
    # The leak checker does not count the objects of the cycle.
    "cycle and leak": (99, "SUMMARY: AddressSanitizer: 100 byte(s) leaked in 1 allocation(s)."),
    "assertion": (-6, "assertion failed: assert_eq(1, 2)"),
    "property": (99, "first.c:7 in past"),
}


def run_tests(tmp_path: Path, source: str, *options: str) -> subprocess.CompletedProcess[str]:
    require_asan()
    program = tmp_path / "memory_test.sl"
    program.write_text(source)
    return compile_program(program, tmp_path / "build", "--test", *options)


def test_a_finding_fails_its_test_and_shows_the_place(tmp_path: Path) -> None:
    c_file = tmp_path / "first.c"
    c_file.write_text(C_CODE)
    link = f"--link-arg={c_file}"
    checked = run_tests(tmp_path, PROGRAM, "--sanitize=address", "--format=json", link)
    assert checked.returncode == 1, checked.stderr
    results = {result["name"]: result for result in json.loads(checked.stdout)["results"]}
    assert {name: result["exit"] for name, result in results.items()} == {
        name: status for name, (status, _) in EXPECTED.items()
    }, checked.stdout
    for name, (status, report) in EXPECTED.items():
        assert report in results[name]["stderr"], name
        assert ("Sanitizer" in results[name]["stderr"]) == (status == 99 and name != "shift"), name
    assert "2 objects are left" in results["cycle and leak"]["stderr"]
    assert results["property"]["property"]["counterexample"] == {"index": "3"}

    # The same tests without the option use another build, which these errors do not end.
    plain = run_tests(tmp_path, PROGRAM, "--format=json", link)
    failed = [result["name"] for result in json.loads(plain.stdout)["results"] if result["status"] == "fail"]
    assert set(failed) <= {"cycle", "cycle and leak", "assertion", "property"}, plain.stdout
    assert "Sanitizer" not in plain.stdout


def test_a_cycle_in_a_worker_is_a_leak(tmp_path: Path) -> None:
    source = """import std.concurrent.worker as worker
from std.concurrent.worker import WorkerError

class Person:
    pub friends: list[Person] = []

fn cycle() -> int32:
    let ana = Person()
    ana.friends.append(ana)
    return 1

async fn run() -> Result[int32, WorkerError]:
    let started = try worker.spawn(cycle)
    return await worker.join(started)

test 'in a worker':
    print(await run())
"""
    assert run_tests(tmp_path, source).returncode == 0
    checked = run_tests(tmp_path, source, "--sanitize=address")
    assert checked.returncode == 1
    assert "LeakSanitizer: detected memory leaks" in checked.stdout


@pytest.mark.parametrize("options", [(), ("--optimize",)])
def test_the_runtime_has_its_own_objects_for_each_kind_of_build(tmp_path: Path, options: tuple[str, ...]) -> None:
    require_asan()
    program = tmp_path / "small_test.sl"
    program.write_text("test 'x':\n    assert true\n")

    def symbols(*sanitize: str) -> str:
        command = [*compiler_command(legacy=True), str(program), "--test", *options, *sanitize]
        subprocess.run(command, cwd=ROOT, check=True, capture_output=True, timeout=180)
        binary = tmp_path / "build/small_test.test"
        return subprocess.run(["nm", binary], capture_output=True, text=True, check=True).stdout

    assert "__asan_report" in symbols("--sanitize=address")
    assert "__asan" not in symbols()
    assert "__asan_report" in symbols("--sanitize=address")
