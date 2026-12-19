"""`sigilc --test` paths that stop before native code: discovery, options, and compile errors.

Coverage program: docs/examples/02-intermediate/20-tests.sl
"""

import sys

import pytest

import src.main as main_module
import src.test_runner as test_runner_module
from src.cli.project import display_path
from src.test_runner import discover


def run_main(monkeypatch, *arguments: str) -> int:
    monkeypatch.setattr(sys, "argv", ["sigilc", *arguments])
    return main_module.main()


def test_discover_finds_test_files_and_files_with_tests(tmp_path) -> None:
    (tmp_path / "nested").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "empty_test.sl").write_text("")
    (tmp_path / "nested/with_tests.sl").write_text("fn f():\n    pass\n\ntest 'x':\n    assert true\n")
    (tmp_path / "plain.sl").write_text("fn test() -> int32:\n    return 1\n# test 'not a declaration'\n")
    (tmp_path / ".hidden/skipped_test.sl").write_text("")
    assert discover(tmp_path) == [tmp_path / "empty_test.sl", tmp_path / "nested/with_tests.sl"]


def test_discover_returns_a_file_as_is(tmp_path) -> None:
    program = tmp_path / "plain.sl"
    assert discover(program) == [program]


@pytest.mark.parametrize("option", ["--check", "--run", "--format=json"])
def test_test_mode_rejects_other_modes(tmp_path, monkeypatch, capsys, option) -> None:
    program = tmp_path / "a_test.sl"
    program.write_text("test 'x':\n    assert true\n")
    assert run_main(monkeypatch, str(program), "--test", option) == 1
    assert "--test cannot be combined" in capsys.readouterr().err


@pytest.mark.parametrize("option", ["--filter=x", "--no-capture"])
def test_runner_options_require_test_mode(tmp_path, monkeypatch, capsys, option) -> None:
    program = tmp_path / "a.sl"
    program.write_text("fn main():\n    pass\n")
    assert run_main(monkeypatch, str(program), option) == 1
    assert "require --test" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["missing.sl", "missing_dir"])
def test_missing_file_is_reported(tmp_path, monkeypatch, capsys, name) -> None:
    assert run_main(monkeypatch, str(tmp_path / name), "--test") == 1
    assert f"No such file or directory: '{tmp_path / name}'" in capsys.readouterr().err


def test_compile_error_stops_before_building(tmp_path, monkeypatch, capsys) -> None:
    program = tmp_path / "bad_test.sl"
    program.write_text("test 'same':\n    assert true\n\ntest 'same':\n    assert true\n")
    build = tmp_path / "build"
    assert run_main(monkeypatch, str(program), "--test", "--build-dir", str(build)) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Duplicate test name 'same'" in captured.err
    assert not build.exists()


def test_check_reports_errors_inside_tests(tmp_path, monkeypatch, capsys) -> None:
    program = tmp_path / "a_test.sl"
    program.write_text("test 'wrong':\n    assert_eq(1, 'one')\n")
    assert run_main(monkeypatch, str(program), "--check", "--format=json") == 0
    assert "Cannot compare int32 with string" in capsys.readouterr().out


def test_internal_codegen_error_is_reported_without_traceback(tmp_path, monkeypatch, capsys) -> None:
    def crash(*_: object, **__: object) -> str:
        raise AssertionError("void element")

    monkeypatch.setattr(test_runner_module, "compile_module_graph", crash)
    program = tmp_path / "a_test.sl"
    program.write_text("test 'x':\n    assert true\n")
    assert run_main(monkeypatch, str(program), "--test", "--build-dir", str(tmp_path / "build")) == 1
    err = capsys.readouterr().err
    assert "internal compiler error in code generation: AssertionError('void element')" in err
    assert "Traceback" not in err


def test_sources_are_named_from_the_working_directory(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert display_path(tmp_path / "tests/math_test.sl") == "tests/math_test.sl"
    assert display_path(tmp_path.parent / "other_test.sl") == str(tmp_path.parent / "other_test.sl")


def test_compile_errors_name_the_file_by_its_path(tmp_path, monkeypatch, capsys) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/bad_test.sl").write_text("test 'wrong':\n    assert_eq(1, 'one')\n")
    monkeypatch.chdir(tmp_path)
    assert run_main(monkeypatch, "tests", "--test") == 1
    assert "--> tests/bad_test.sl:2:5" in capsys.readouterr().err
