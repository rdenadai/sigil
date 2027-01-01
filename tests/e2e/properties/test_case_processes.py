"""The process of a case: who may report for it, when it ends, and how much of it is recorded.

Coverage program: docs/examples/02-intermediate/20b-property-tests.sl.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from src.properties.process import property_process
from src.properties.runner import PropertySettings, run_property
from tests.e2e.native_harness import E2E_SKIP, ROOT, compiler_command
from tests.e2e.properties.programs import property_binary, results

pytestmark = [pytest.mark.e2e, E2E_SKIP]

FORKS = """import std.system.process as process

extern 'C' fn fork() -> int32

test 'forks'(number: int32):
    unsafe:
        if number > 3 and fork() != 0:
            process.exit(0)
"""

ENDLESS_GENERATOR = """from std.language.testing import Draw

fn endless() -> int32 & {Draw}:
    let sum = 0
    loop true:
        sum := perform Draw.int32(0, 1)
    return sum

test 'draws for ever'(number: int32 from endless()):
    assert number == 0
"""

LARGE = """from std.language.testing import Draw

fn many() -> int32 & {Draw}:
    let last = 0
    for i in 0..100000:
        last := perform Draw.int32(0, 1)
    return last

test 'large'(number: int32 from many()):
    assert false
"""


def test_a_process_that_the_program_forks_does_not_speak_for_the_test(tmp_path: Path) -> None:
    found = results(tmp_path, FORKS)["forks"]
    assert found["status"] == "fail", found
    assert found["message"] == "the program ended with exit status 0 in the middle of a case"
    assert found["property"]["counterexample"] == {"number": "4"}


def is_running(process: int) -> bool:
    try:
        # A process that ended and waits for its parent counts as gone.
        return Path(f"/proc/{process}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
    except OSError:
        return False


@pytest.fixture(scope="module")
def build_folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One folder for the runners below, so that only the first of them compiles the C runtime."""
    return tmp_path_factory.mktemp("build")


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP, signal.SIGKILL], ids=lambda number: number.name)
def test_a_case_ends_with_its_runner(tmp_path: Path, build_folder: Path, number: signal.Signals) -> None:
    program = tmp_path / "program.sl"
    program.write_text("test 'endless'(number: int32):\n    loop true:\n        continue\n")
    folder = tmp_path / "temporary"
    folder.mkdir()
    # The native runner keeps its status in the private build workspace.
    # A killed runner can leave it behind, so isolate each native invocation.
    standalone = bool(os.environ.get("SIGIL_STANDALONE_E2E"))
    if standalone:
        build_folder = tmp_path / "build"
    workspace = build_folder if standalone else folder
    pattern = ".sigil-build-*" if standalone else "sigil-property-*"
    status = "property-status.*" if standalone else "status"
    runner = subprocess.Popen(
        [*compiler_command(legacy=True), str(program), "--test", "--build-dir", str(build_folder)],
        cwd=ROOT,
        env={**os.environ, "TMPDIR": str(folder)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    case = None
    try:
        children = Path(f"/proc/{runner.pid}/task/{runner.pid}/children")
        deadline = time.monotonic() + 60
        while case is None and time.monotonic() < deadline:
            time.sleep(0.02)
            if any(workspace.glob(f"{pattern}/{status}")):
                case = next(map(int, children.read_text().split()), None)
        assert case is not None
        runner.send_signal(number)
        runner.wait(10)
        assert runner.returncode == (-number if number == signal.SIGKILL else 128 + number)
        deadline = time.monotonic() + 5
        while is_running(case) and time.monotonic() < deadline:
            time.sleep(0.02)
        assert not is_running(case)
        # Nothing can clean up after SIGKILL.
        assert number == signal.SIGKILL or not list(workspace.glob(pattern))
    finally:
        runner.kill()
        runner.wait()
        if case is not None and is_running(case):
            os.kill(case, signal.SIGKILL)


def test_property_cache_lookup_leaves_no_extra_build_workspace(tmp_path: Path) -> None:
    # Without an explicit seed the runner consults the replay cache.
    passed = results(tmp_path, "test 'ok'(n: int32):\n    assert n == n\n", seed=None)["ok"]
    assert passed["status"] == "pass", passed
    assert not list((tmp_path / "build").glob(".sigil-build-*"))


def test_the_choices_of_an_endless_generator_have_a_limit(tmp_path: Path) -> None:
    binary = property_binary(tmp_path, ENDLESS_GENERATOR)
    process, folder = property_process(binary, 0)
    with folder:
        full = 8 * ((1 << 16) + 1)
        # A second is enough for that many choices, except on a busy machine.
        for seconds in (1, 9):
            ending = process.run_cases(1, 0, 1, seconds)
            assert ending.exit is None
            if process.status_file.stat().st_size >= full:
                break
        assert process.status_file.stat().st_size == full


def test_a_case_with_too_many_choices_is_reported_as_it_is(tmp_path: Path) -> None:
    binary = property_binary(tmp_path, LARGE)
    started = time.monotonic()
    saved = tmp_path / "failures.json"
    ending, report = run_property(binary, 0, "large", PropertySettings(seed=1), 60, failures=saved, capture=True)
    assert time.monotonic() - started < 10
    assert not ending.passed and not report.flaky and report.shrinks == 0
    assert report.counterexample is not None and report.counterexample["number"] in "01"
    assert report.lines("x")[0] == "property failed after 1 case; the case is too large to shrink"
    # Its choices are not complete, so nothing is saved.
    assert not saved.exists()
