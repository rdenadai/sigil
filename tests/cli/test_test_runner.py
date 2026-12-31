"""`sigilc --test` paths that stop before native code: discovery, options, and compile errors.

Coverage program: docs/examples/02-intermediate/20-tests.sl
"""

import json
import re
import sys
from pathlib import Path

import pytest

import src.main as main_module
import src.test_runner as test_runner_module
from src.cli import sanitizers
from src.cli.command import main as sigil
from src.cli.project import display_path
from src.test_runner import discover
from tests.cli.legacy_checks import legacy_command, public_command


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


def test_public_discovery_checks_declarations_outside_test_suffix(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "nested").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / ".hidden/broken_test.sl").write_text("fn (")
    (tmp_path / "broken.sl").write_text("fn (\n# test 'only a comment'\n")
    (tmp_path / "nested/sample.sl").write_text("test 'wrong':\n    assert_eq(1, 'one')\n")
    assert public_command(["test", ".", "--format=json"]) == 1
    captured = capsys.readouterr()
    assert captured.err == ""
    [diagnostic] = json.loads(captured.out)["diagnostics"]
    assert (diagnostic["file"], diagnostic["code"]) == ("nested/sample.sl", "E0300")
    assert not (tmp_path / "build").exists()


def test_discover_returns_a_file_as_is(tmp_path) -> None:
    program = tmp_path / "plain.sl"
    assert discover(program) == [program]


@pytest.mark.parametrize("option", ["--check", "--run"])
def test_test_mode_rejects_other_modes(tmp_path, capsys, option) -> None:
    program = tmp_path / "a_test.sl"
    program.write_text("test 'x':\n    assert true\n")
    assert legacy_command([str(program), "--test", option]) == 1
    assert "--test cannot be combined" in capsys.readouterr().err


@pytest.mark.parametrize("option", ["--filter=x", "--no-capture", "--fail-fast", "--sanitize=address"])
def test_runner_options_require_test_mode(tmp_path, capsys, option) -> None:
    program = tmp_path / "a.sl"
    program.write_text("fn main():\n    pass\n")
    assert legacy_command([str(program), option]) == 1
    assert re.search("requires? --test", capsys.readouterr().err)


@pytest.mark.parametrize(
    ("platform", "tools", "message"),
    [
        ("darwin", {}, "Error: --sanitize=address works only on Linux\n"),
        ("linux", {"cc": "exit 0"}, "Error: --sanitize=address needs `opt` of LLVM, beside `llc`\n"),
        ("linux", {"opt": ""}, "Command not found: cc\n"),
        ("linux", {"opt": "", "cc": "echo 'cannot find -lasan' >&2; exit 1"}, "dnf install libasan libubsan\n"),
        ("linux", {"opt": "", "cc": "echo 'cannot find -lasan' >&2; exit 1"}, "said:\ncannot find -lasan\n"),
    ],
)
def test_sanitize_says_what_is_missing(tmp_path, monkeypatch, capsys, platform, tools, message) -> None:
    program = tmp_path / "a_test.sl"
    program.write_text("test 'x':\n    assert true\n")
    folder = tmp_path / "bin"
    folder.mkdir()
    for name, body in tools.items():
        (folder / name).write_text(f"#!/bin/sh\n{body}\n")
        (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.setattr(sanitizers.sys, "platform", platform)
    monkeypatch.setattr(main_module, "c_compiler", lambda: "cc")
    assert sigil(["test", str(program), "--sanitize=address", "--format=json"]) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out)["results"] == []
    assert message in captured.err
    assert not (tmp_path / "build").exists()


def test_address_is_the_only_sanitizer(tmp_path, capsys) -> None:
    try:
        status = public_command(["test", str(tmp_path), "--sanitize=thread"])
    except SystemExit as stopped:  # argparse on the reference path
        status = stopped.code
    assert status == 2
    assert "invalid choice: 'thread'" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["missing.sl", "missing_dir"])
def test_missing_file_is_reported(tmp_path, capsys, name) -> None:
    assert legacy_command([str(tmp_path / name), "--test"]) == 1
    assert f"No such file or directory: '{tmp_path / name}'" in capsys.readouterr().err


def test_compile_error_stops_before_building(tmp_path, capsys) -> None:
    program = tmp_path / "bad_test.sl"
    program.write_text("test 'same':\n    assert true\n\ntest 'same':\n    assert true\n")
    build = tmp_path / "build"
    assert legacy_command([str(program), "--test", "--build-dir", str(build)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Duplicate test name 'same'" in captured.err
    assert not build.exists()


def test_file_in_place_of_the_build_folder_is_reported(tmp_path, capsys) -> None:
    program = tmp_path / "nested/some_test.sl"
    program.parent.mkdir()
    program.write_text("test 'a':\n    assert true\n")
    (program.parent / "build").write_text("")
    # An absolute build folder holds one subfolder per source folder; an executable may have its name.
    (tmp_path / "out").mkdir()
    (tmp_path / "out/nested").write_text("")

    assert legacy_command([str(program), "--test"]) == 1
    taken = program.parent / "build"
    assert f"Error: build dir '{taken}' is not a directory; pass --build-dir" in capsys.readouterr().err
    assert legacy_command([str(tmp_path), "--test", "--build-dir", str(tmp_path / "out")]) == 1
    taken = tmp_path / "out/nested"
    assert f"Error: build dir '{taken}' is not a directory; pass --build-dir" in capsys.readouterr().err


def test_check_reports_errors_inside_tests(tmp_path, capsys) -> None:
    program = tmp_path / "a_test.sl"
    program.write_text("test 'wrong':\n    assert_eq(1, 'one')\n")
    assert legacy_command([str(program), "--check", "--format=json"]) == 0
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
    assert legacy_command(["tests", "--test"]) == 1
    assert "--> tests/bad_test.sl:2:5" in capsys.readouterr().err


def fake_binaries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *files: tuple[str, list[str]]) -> list[Path]:
    """Stand in for compiled test binaries: a test whose name starts with `bad` exits 3 after writing output."""
    sources = []
    for name, tests in files:
        source = tmp_path / name
        source.write_text("".join(f"test '{test}':\n    assert true\n" for test in tests))
        script = tmp_path / f"{source.stem}.bin"
        failing = " ".join(str(index) for index, test in enumerate(tests) if test.startswith("bad"))
        script.write_text(
            f'#!/bin/sh\necho "out $1"\nfor bad in {failing}; do [ "$1" = "$bad" ] && echo "err $1" >&2 && exit 3; done\n'
            "exit 0\n"
        )
        script.chmod(0o755)
        sources.append(source)

    def build(path: Path, *_: object, **__: object) -> test_runner_module.TestBinary:
        tests = dict(files)[path.name]
        executable = tmp_path / f"{path.stem}.bin"
        built = test_runner_module.BuildFiles(tmp_path)
        return test_runner_module.TestBinary(path, executable, tests, f"tests/{path.name}", frozenset(), built)

    monkeypatch.setattr(test_runner_module, "_build", build)
    return sources


def test_fail_fast_stops_after_the_first_failure(tmp_path, monkeypatch, capsys) -> None:
    fake_binaries(tmp_path, monkeypatch, ("a_test.sl", ["good", "bad one", "never"]), ("b_test.sl", ["later"]))
    assert run_main(monkeypatch, str(tmp_path), "--test", "--fail-fast") == 1
    out = capsys.readouterr().out
    assert "test good ... ok\ntest bad one ... FAILED\n" in out
    assert "never" not in out and "later" not in out
    assert "--- stderr ---\nerr 1\nexit status 3" in out
    assert out.endswith("\n1 passed, 1 failed\n")


def test_fail_fast_runs_everything_when_all_pass(tmp_path, monkeypatch, capsys) -> None:
    fake_binaries(tmp_path, monkeypatch, ("a_test.sl", ["one", "two"]), ("b_test.sl", ["three"]))
    assert sigil(["test", str(tmp_path), "--fail-fast"]) == 0
    assert capsys.readouterr().out.endswith("\n3 passed, 0 failed\n")


def test_json_reports_every_test_that_ran(tmp_path, monkeypatch, capsys) -> None:
    fake_binaries(tmp_path, monkeypatch, ("a_test.sl", ["good", "bad one"]))
    assert run_main(monkeypatch, str(tmp_path / "a_test.sl"), "--test", "--format=json") == 1
    envelope = json.loads(capsys.readouterr().out)
    assert envelope == {
        "schema": "sigilc.tests/1",
        "results": [
            {
                "file": "tests/a_test.sl",
                "name": "good",
                "status": "pass",
                "exit": 0,
                "stdout": "out 0\n",
                "stderr": "",
                "message": None,
            },
            {
                "file": "tests/a_test.sl",
                "name": "bad one",
                "status": "fail",
                "exit": 3,
                "stdout": "out 1\n",
                "stderr": "err 1\n",
                "message": "exit status 3",
            },
        ],
        "diagnostics": [],
    }


def test_json_with_fail_fast_and_filter(tmp_path, monkeypatch, capsys) -> None:
    fake_binaries(tmp_path, monkeypatch, ("a_test.sl", ["good", "bad one", "bad two"]))
    assert sigil(["test", str(tmp_path), "--format=json", "--fail-fast", "--filter=bad"]) == 1
    results = json.loads(capsys.readouterr().out)["results"]
    assert [(result["name"], result["status"]) for result in results] == [("bad one", "fail")]


def test_json_puts_compile_errors_in_diagnostics(tmp_path, monkeypatch, capsys) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/bad_test.sl").write_text("test 'wrong':\n    assert_eq(1, 'one')\n")
    monkeypatch.chdir(tmp_path)
    assert public_command(["test", "tests", "--format=json", "--build-dir", str(tmp_path / "build")]) == 1
    captured = capsys.readouterr()
    envelope = json.loads(captured.out)
    assert envelope["schema"] == "sigilc.tests/1"
    assert envelope["results"] == []
    [diagnostic] = envelope["diagnostics"]
    assert diagnostic["file"] == "tests/bad_test.sl"
    assert (diagnostic["stage"], diagnostic["line"], diagnostic["column"]) == ("analyzer", 2, 5)
    assert "Cannot compare int32 with string" in diagnostic["message"]
    assert captured.err == ""
    assert not (tmp_path / "build").exists()


def test_json_keeps_other_errors_on_stderr(tmp_path, capsys) -> None:
    assert legacy_command([str(tmp_path / "missing.sl"), "--test", "--format=json"]) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"schema": "sigilc.tests/1", "results": [], "diagnostics": []}
    assert "No such file or directory" in captured.err


def test_json_rejects_no_capture(tmp_path, capsys) -> None:
    assert legacy_command([str(tmp_path), "--test", "--format=json", "--no-capture"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "--no-capture cannot be combined with --format=json" in captured.err


def test_json_still_writes_the_envelope_when_the_toolchain_exits(tmp_path, monkeypatch, capsys) -> None:
    def fail_link(*_: object, **__: object) -> bool:
        print("Error: link failed", file=sys.stderr)
        raise SystemExit(1)

    monkeypatch.setattr(main_module, "run_command", lambda *_, **__: None)
    monkeypatch.setattr(main_module, "link_program", fail_link)
    program = tmp_path / "a_test.sl"
    program.write_text("test 'x':\n    assert true\n")
    status = run_main(monkeypatch, str(program), "--test", "--format=json", "--build-dir", str(tmp_path / "build"))
    assert status == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"schema": "sigilc.tests/1", "results": [], "diagnostics": []}
    assert "link failed" in captured.err


@pytest.mark.parametrize("json_output", [False, True])
def test_output_cut_inside_a_utf8_sequence_is_replaced(tmp_path, monkeypatch, capsys, json_output) -> None:
    [source] = fake_binaries(tmp_path, monkeypatch, ("a_test.sl", ["trap"]))
    # Multibyte output, then a trap before the sequence ends.
    (tmp_path / "a_test.bin").write_text("#!/bin/sh\nprintf 'caf\\303'\nkill -ILL $$\n")
    arguments = [str(source), "--test", *(["--format=json"] if json_output else [])]
    assert run_main(monkeypatch, *arguments) == 1
    out = capsys.readouterr().out
    if json_output:
        [result] = json.loads(out)["results"]
        assert (result["stdout"], result["exit"]) == ("caf�", -4)
    else:
        assert "caf�" in out
        assert "killed by signal SIGILL" in out
