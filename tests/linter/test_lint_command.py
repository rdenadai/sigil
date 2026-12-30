"""`sigil lint`: exit status, text and JSON output, folders, and project configuration."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.cli import main as reference_cli
from src.linter import command
from tests.cli.legacy_checks import legacy_command, public_command as sigil

UNUSED = "fn main() -> None:\n    let unused = 1\n"
CLEAN = "fn main() -> None:\n    print(1)\n"


def test_warnings_print_like_compiler_diagnostics_and_exit_0(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "main.sl"
    path.write_text(UNUSED)

    assert sigil(["lint", str(path)]) == 0

    assert capsys.readouterr().out == (
        "warning[L0001]: unused variable `unused`\n"
        f"  --> {path}:2:9\n"
        "   |\n"
        " 2 |     let unused = 1\n"
        "   |         ^^^^^^\n"
    )


def test_denied_rule_exits_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "sigil.toml").write_text('[package]\nname = "demo"\n\n[lint]\ndeny = ["unused-variable"]\n')
    (tmp_path / "main.sl").write_text(UNUSED)

    assert sigil(["lint", str(tmp_path)]) == 1
    assert capsys.readouterr().out.startswith("error[L0001]: unused variable `unused`\n")


def test_config_error_points_into_the_manifest(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "sigil.toml").write_text('[package]\nname = "demo"\n\n[lint]\nallow = ["unused-varaible"]\n')
    (tmp_path / "main.sl").write_text(CLEAN)

    assert sigil(["lint", str(tmp_path)]) == 1
    output = capsys.readouterr().out
    assert output.startswith("error[lint-config]: unknown lint rule 'unused-varaible'\n")
    assert f"--> {tmp_path.resolve() / 'sigil.toml'}:5:10\n" in output


def test_json_envelope(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "main.sl"
    path.write_text(UNUSED)

    assert sigil(["lint", "--format=json", str(path)]) == 0

    envelope = json.loads(capsys.readouterr().out)
    assert envelope == {
        "schema": "sigilc.diagnostics/1",
        "file": str(path),
        "diagnostics": [
            {
                "stage": "lint",
                "severity": "warning",
                "code": "L0001",
                "rule": "unused-variable",
                "message": "unused variable `unused`",
                "file": str(path),
                "line": 2,
                "column": 9,
                "endLine": 2,
                "endColumn": 15,
                "note": None,
                "help": None,
            }
        ],
    }


def test_json_for_several_paths_names_each_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "a.sl").write_text(UNUSED)
    (tmp_path / "b.sl").write_text("fn main() -> None:\n    let x = \n")

    assert sigil(["lint", "--format=json", str(tmp_path / "a.sl"), str(tmp_path / "b.sl")]) == 1

    envelope = json.loads(capsys.readouterr().out)
    assert envelope["file"] is None
    assert [(item["file"], item["stage"]) for item in envelope["diagnostics"]] == [
        (str(tmp_path / "a.sl"), "lint"),
        (str(tmp_path / "b.sl"), "parser"),
    ]


def test_folders_skip_hidden_entries_and_report_files_that_do_not_compile(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "nested").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "nested/one.sl").write_text(UNUSED)
    (tmp_path / ".hidden/two.sl").write_text(UNUSED)
    (tmp_path / "broken.sl").write_text("fn main() -> None:\n    print(missing)\n")
    (tmp_path / "notes.txt").write_text("let unused = 1\n")

    assert sigil(["lint", str(tmp_path)]) == 1

    output = capsys.readouterr().out
    assert f"{tmp_path / 'broken.sl'}: not linted; it does not compile\n" in output
    assert "Undefined variable 'missing'" in output
    assert f"--> {tmp_path / 'nested/one.sl'}:2:9" in output
    assert ".hidden" not in output


def test_missing_path_is_an_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert sigil(["lint", str(tmp_path / "absent.sl")]) == 1
    assert capsys.readouterr().err == f"Error: File '{tmp_path / 'absent.sl'}' not found.\n"


def test_clean_file_prints_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "main.sl").write_text(CLEAN)
    assert sigil(["lint", str(tmp_path / "main.sl")]) == 0
    assert capsys.readouterr() == ("", "")


def test_check_never_reports_lint_findings(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "main.sl"
    path.write_text(UNUSED)

    assert legacy_command([str(path), "--check", "--format=json"]) == 0
    assert json.loads(capsys.readouterr().out)["diagnostics"] == []
    assert sigil(["check", str(path)]) == 0
    assert capsys.readouterr() == ("", "")


def test_an_internal_error_in_one_file_keeps_the_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real = command.name_findings

    def crash_on_a(program, lines):  # type: ignore[no-untyped-def]
        if any("crash" in line for line in lines):
            raise RecursionError("maximum recursion depth exceeded")
        return real(program, lines)

    monkeypatch.setattr(command, "name_findings", crash_on_a)
    (tmp_path / "a.sl").write_text("fn main() -> None:\n    print('crash')\n")
    (tmp_path / "b.sl").write_text(UNUSED)

    assert reference_cli(["lint", "--format=json", str(tmp_path)]) == 1

    captured = capsys.readouterr()
    assert [item["file"] for item in json.loads(captured.out)["diagnostics"]] == [str(tmp_path / "b.sl")]
    assert captured.err == (
        f"Error: internal error while linting '{tmp_path / 'a.sl'}': "
        "RecursionError('maximum recursion depth exceeded')\n"
    )
