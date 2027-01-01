"""`sigilc --test`: one native binary per file, one process per test.

Coverage program: docs/examples/02-intermediate/20-tests.sl
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src import runtime_sources, test_runner
from tests.e2e.native_harness import E2E_SKIP, NATIVE_ONLY, ROOT, _runtime_objects, compile_program


pytestmark = [pytest.mark.e2e, E2E_SKIP]

MIXED = """effect Log:
    fn write(message: string) -> None:
        ...

fn logged(value: int32) -> int32 & {Log}:
    perform Log.write(`got {value}`)
    return value * 2

fn divide(a: int32, b: int32) -> int32:
    return a // b

test 'passes quietly':
    print('hidden output')
    assert logged_twice() == 8

fn logged_twice() -> int32:
    return handle logged(4):
        effect Log.write(message) => resume None

test 'fails with values':
    print('shown output')
    assert `a{1}` == 'a2'

test 'traps':
    print(divide(1, 0))

test 'runs after the trap':
    assert 1 != 2
"""


def run_tests(tmp_path: Path, target: Path, *options: str):
    return compile_program(target, tmp_path / "build", "--test", *options)


def test_each_test_runs_in_its_own_process(tmp_path: Path) -> None:
    program = tmp_path / "mixed_test.sl"
    program.write_text(MIXED)
    result = run_tests(tmp_path, program)
    assert result.returncode == 1, result.stderr
    lines = result.stdout.splitlines()
    assert lines[:5] == [
        f"running 4 tests from {program}",
        "test passes quietly ... ok",
        "test fails with values ... FAILED",
        "test traps ... FAILED",
        "test runs after the trap ... ok",
    ]
    assert lines[-1] == "2 passed, 2 failed"
    assert "hidden output" not in result.stdout
    failures = result.stdout[result.stdout.index("failures:") :]
    assert "shown output" in failures
    # The compiler runs from the repository root and names a file by its path from there when it can.
    shown = program.relative_to(ROOT) if program.is_relative_to(ROOT) else program
    # The Python reference shows no operands.
    assert f"assertion failed: assert `a{{1}}` == 'a2'\n  --> {shown}:22:5\n" in failures
    assert "killed by signal SIGABRT" in failures
    assert "killed by signal SIGILL" in failures


def test_filter_selects_tests_by_name(tmp_path: Path) -> None:
    program = tmp_path / "mixed_test.sl"
    program.write_text(MIXED)
    result = run_tests(tmp_path, program, "--filter", "quiet")
    assert result.returncode == 0, result.stdout
    assert result.stdout == f"running 1 test from {program}\ntest passes quietly ... ok\n\n1 passed, 0 failed\n"


def test_no_capture_shows_passing_output(tmp_path: Path) -> None:
    program = tmp_path / "mixed_test.sl"
    program.write_text(MIXED)
    result = run_tests(tmp_path, program, "--filter=quiet", "--no-capture")
    assert result.returncode == 0, result.stdout
    assert "hidden output\ntest passes quietly ... ok" in result.stdout


@NATIVE_ONLY
def test_fail_fast_and_json_report_native_results(tmp_path: Path) -> None:
    program = tmp_path / "mixed_test.sl"
    program.write_text(MIXED)
    result = run_tests(tmp_path, program, "--fail-fast", "--format=json")
    assert result.returncode == 1, result.stderr
    envelope = json.loads(result.stdout)
    assert envelope["schema"] == "sigilc.tests/1"
    assert envelope["diagnostics"] == []
    first, failed = envelope["results"]
    assert (first["name"], first["status"], first["exit"], first["stdout"]) == (
        "passes quietly",
        "pass",
        0,
        "hidden output\n",
    )
    assert (failed["name"], failed["status"], failed["exit"]) == ("fails with values", "fail", -6)
    assert "  left:  a1\n  right: a2\n" in failed["stderr"]


def test_directory_runs_test_files_and_files_with_tests(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "nested").mkdir(parents=True)
    (project / "numbers.sl").write_text(
        "export fn double(value: int32) -> int32:\n    return value * 2\n\ntest 'doubles':\n    assert double(2) == 4\n"
    )
    (project / "nested/numbers_test.sl").write_text(
        "from numbers import double\n\nlet base = double(5)\n\ntest 'uses the module':\n    assert base == 10\n"
    )
    (project / "nested/numbers.sl").write_text("export fn double(value: int32) -> int32:\n    return value + value\n")
    # Without a test declaration this file is not compiled, so its error stays unreported.
    (project / "broken.sl").write_text("fn main():\n    let x: int32 = 'text'\n")
    result = run_tests(tmp_path, project)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == (
        f"running 1 test from {project / 'nested/numbers_test.sl'}\n"
        "test uses the module ... ok\n"
        f"running 1 test from {project / 'numbers.sl'}\n"
        "test doubles ... ok\n"
        "\n2 passed, 0 failed\n"
    )


def test_compile_errors_keep_their_diagnostics(tmp_path: Path) -> None:
    program = tmp_path / "bad_test.sl"
    program.write_text("test 'wrong type':\n    assert 1 == 'one'\n")
    result = run_tests(tmp_path, program)
    assert result.returncode == 1
    assert result.stdout == ""
    assert "Cannot compare int32 with string" in result.stderr
    assert "bad_test.sl:2:" in result.stderr


@NATIVE_ONLY
def test_example_tests_pass(tmp_path: Path) -> None:
    example = ROOT / "docs/examples/02-intermediate/20-tests.sl"
    result = run_tests(tmp_path, example)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.endswith("\n6 passed, 0 failed\n")


def test_project_tests_import_from_the_project_root(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "lib").mkdir(parents=True)
    (project / "tests").mkdir()
    (project / "sigil.toml").write_text('[package]\nname = "demo"\n')
    (project / "lib/util.sl").write_text("export fn double(value: int32) -> int32:\n    return value * 2\n")
    (project / "tests/util_test.sl").write_text(
        "from lib.util import double\n\ntest 'doubles from the root':\n    assert double(3) == 6\n"
    )
    result = run_tests(tmp_path, project / "tests")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.endswith("test doubles from the root ... ok\n\n1 passed, 0 failed\n")


def test_same_file_names_in_two_folders_keep_their_own_binaries(tmp_path: Path) -> None:
    for folder, expected in (("a", 1), ("b", 2)):
        (tmp_path / "suite" / folder).mkdir(parents=True)
        (tmp_path / "suite" / folder / "x_test.sl").write_text(f"test 'from {folder}':\n    assert 1 == {expected}\n")
    result = run_tests(tmp_path, tmp_path / "suite")
    assert result.returncode == 1
    assert "test from a ... ok\n" in result.stdout
    assert "test from b ... FAILED\n" in result.stdout
    assert (tmp_path / "build/a/x_test.test").is_file()
    assert (tmp_path / "build/b/x_test.test").is_file()


def test_json_exit_of_a_signal_and_a_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    objects = _runtime_objects()
    monkeypatch.setattr(
        runtime_sources,
        "runtime_inputs",
        lambda: [str((objects / source).with_suffix(".o")) for source in runtime_sources.RUNTIME_SOURCES],
    )
    monkeypatch.setattr(test_runner, "TEST_TIMEOUT", 1)
    program = tmp_path / "ends_test.sl"
    program.write_text(
        """fn divide(a: int32, b: int32) -> int32:
    return a // b

test 'traps':
    print(divide(1, 0))

test 'spins':
    let count: int64 = 0
    loop count >= 0:
        count := count + 1
"""
    )
    status = test_runner.run_tests(
        program, tmp_path / "build", name_filter=None, capture=True, optimize=False, json_output=True
    )
    assert status == 1
    traps, spins = json.loads(capsys.readouterr().out)["results"]
    assert (traps["status"], traps["exit"], traps["message"]) == ("fail", -4, "killed by signal SIGILL")
    assert (spins["status"], spins["exit"], spins["message"]) == ("fail", None, "timed out after 1s")
