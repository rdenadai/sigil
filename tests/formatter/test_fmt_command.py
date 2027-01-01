"""`sigil fmt` formats files in place, checks or diffs them, and formats standard input."""

from __future__ import annotations

import io
import json
import os
import stat
from pathlib import Path

import pytest

from src.cli import main as reference_cli
from src.formatter import layout
from tests.cli.legacy_checks import public_command as sigil

MESSY = "fn main() -> None:\n  let x:int32=1\n"
CLEAN = "fn main() -> None:\n    let x: int32 = 1\n"
BROKEN = "fn main(:\n"


def feed(monkeypatch: pytest.MonkeyPatch, source: str | bytes) -> None:
    data = source.encode("utf-8") if isinstance(source, str) else source
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(data), encoding="utf-8"))


def test_formats_files_in_place_and_leaves_clean_files_alone(tmp_path: Path) -> None:
    messy, clean = tmp_path / "messy.sl", tmp_path / "clean.sl"
    messy.write_text(MESSY)
    clean.write_text(CLEAN)

    assert sigil(["fmt", str(messy), str(clean)]) == 0
    assert messy.read_text() == CLEAN
    assert clean.read_text() == CLEAN


def test_a_failed_write_keeps_the_original_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    messy = tmp_path / "messy.sl"
    messy.write_text(MESSY)

    def fail(source: object, target: object) -> None:
        raise OSError(27, "File too large")

    monkeypatch.setattr("os.replace", fail)
    assert reference_cli(["fmt", str(messy)]) == 1
    assert messy.read_text() == MESSY
    assert [path.name for path in tmp_path.iterdir()] == ["messy.sl"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write a read-only file")
def test_a_read_only_file_is_reported_and_the_next_file_is_formatted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    locked, messy = tmp_path / "locked.sl", tmp_path / "messy.sl"
    for path in (locked, messy):
        path.write_text(MESSY)
    locked.chmod(0o444)

    assert sigil(["fmt", str(locked), str(messy)]) == 1
    assert capsys.readouterr().err.startswith(f"Error: cannot write '{locked}': ")
    assert locked.read_text() == MESSY
    assert messy.read_text() == CLEAN


def test_formatting_keeps_the_file_mode(tmp_path: Path) -> None:
    messy = tmp_path / "messy.sl"
    messy.write_text(MESSY)
    messy.chmod(0o640)

    assert sigil(["fmt", str(messy)]) == 0
    assert messy.read_text() == CLEAN
    assert stat.S_IMODE(messy.stat().st_mode) == 0o640


def test_check_exits_1_and_names_the_file_without_writing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    messy = tmp_path / "messy.sl"
    messy.write_text(MESSY)

    assert sigil(["fmt", "--check", str(messy)]) == 1
    assert capsys.readouterr().out == f"would reformat {messy}\n"
    assert messy.read_text() == MESSY

    messy.write_text(CLEAN)
    assert sigil(["fmt", "--check", str(messy)]) == 0


def test_diff_prints_a_unified_diff_without_writing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    messy = tmp_path / "messy.sl"
    messy.write_text(MESSY)

    assert sigil(["fmt", "--diff", str(messy)]) == 1
    out = capsys.readouterr().out
    assert f"--- {messy}\n+++ {messy}\n" in out
    assert "-  let x:int32=1\n+    let x: int32 = 1\n" in out
    assert messy.read_text() == MESSY


def test_diff_shows_a_missing_final_newline(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "main.sl"
    path.write_text(CLEAN.rstrip("\n"))

    assert sigil(["fmt", "--diff", str(path)]) == 1
    assert "\\ No newline at end of file\n" in capsys.readouterr().out


@pytest.mark.parametrize("separator", ["\r", "\x0c"], ids=["carriage-return", "form-feed"])
def test_diff_splits_lines_like_the_compiler(
    separator: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "main.sl"
    path.write_bytes(f"let x=1{separator}let y=2\n".encode())

    assert sigil(["fmt", "--diff", str(path)]) == 1
    out = capsys.readouterr().out
    assert out.endswith("-let x=1\n-let y=2\n+let x = 1\n+let y = 2\n")
    assert separator not in out
    assert "No newline" not in out


def test_parse_errors_leave_the_file_unchanged(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    broken, messy = tmp_path / "broken.sl", tmp_path / "messy.sl"
    broken.write_text(BROKEN)
    messy.write_text(MESSY)

    assert sigil(["fmt", str(broken), str(messy)]) == 1
    assert broken.read_text() == BROKEN
    assert messy.read_text() == CLEAN  # One bad file does not stop the others.
    assert capsys.readouterr().err.startswith(f"{broken}: not formatted\n")


def test_a_formatter_failure_names_the_whole_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(layout, "_code", lambda line, line_tokens: "let x = 2")
    path = tmp_path / "main.sl"
    path.write_text("let x = 1\n")

    assert reference_cli(["fmt", str(path)]) == 1
    assert f"formatting '{path}' would change its tokens" in capsys.readouterr().err
    assert path.read_text() == "let x = 1\n"


def test_deep_nesting_is_reported_like_a_parse_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    deep, messy = tmp_path / "deep.sl", tmp_path / "messy.sl"
    deep.write_text("let x = " + "(" * 4000 + "1" + ")" * 4000 + "\n")
    messy.write_text(MESSY)

    assert sigil(["fmt", str(deep), str(messy)]) == 1
    assert capsys.readouterr().err.startswith(f"{deep}: not formatted\nerror[E0415]: Source nests too deeply")
    assert messy.read_text() == CLEAN


def test_directories_are_searched_for_source_files(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / ".hidden").mkdir()
    nested, hidden, other = tmp_path / "pkg" / "a.sl", tmp_path / ".hidden" / "b.sl", tmp_path / "notes.txt"
    for path in (nested, hidden, other):
        path.write_text(MESSY)
    (tmp_path / "link.sl").symlink_to(hidden)

    assert sigil(["fmt", str(tmp_path)]) == 0
    assert nested.read_text() == CLEAN
    assert hidden.read_text() == MESSY
    assert other.read_text() == MESSY


def test_default_target_is_the_current_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "main.sl").write_text(MESSY)
    monkeypatch.chdir(tmp_path)

    assert sigil(["fmt", "--check"]) == 1


def test_explicit_paths_that_are_not_source_files_are_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = tmp_path / "notes.txt"
    text.write_text(MESSY)
    link = tmp_path / "link.sl"
    link.symlink_to(text)

    assert sigil(["fmt", str(text), str(link), str(tmp_path / "missing.sl")]) == 1
    err = capsys.readouterr().err
    assert "is not a .sl file" in err
    assert "refusing to follow symlink" in err
    assert "not found" in err
    assert text.read_text() == MESSY


def test_a_symlinked_directory_argument_is_refused_as_a_symlink(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "real").mkdir()
    (tmp_path / "real" / "main.sl").write_text(MESSY)
    link = tmp_path / "linkdir"
    link.symlink_to(tmp_path / "real")

    assert sigil(["fmt", str(link)]) == 1
    assert capsys.readouterr().err == f"Error: refusing to follow symlink '{link}'.\n"
    assert (tmp_path / "real" / "main.sl").read_text() == MESSY


def test_stdin_writes_the_formatted_source(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    feed(monkeypatch, MESSY)

    assert sigil(["fmt", "--stdin"], forward_stdin=True) == 0
    assert capsys.readouterr().out == CLEAN


def test_stdin_reports_parse_errors_as_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    feed(monkeypatch, BROKEN)

    assert sigil(["fmt", "--stdin"], forward_stdin=True) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("Error: ")


def test_stdin_reports_parse_errors_as_a_json_envelope(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    feed(monkeypatch, "let s = 'open\n")

    assert sigil(["fmt", "--stdin", "--format=json"], forward_stdin=True) == 1
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["schema"] == "sigilc.diagnostics/1"
    assert envelope["file"] == "<stdin>"
    assert envelope["diagnostics"][0]["stage"] == "lexer"
    assert envelope["diagnostics"][0]["line"] == 1


def json_errors(capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["schema"] == "sigilc.diagnostics/1"
    assert envelope["file"] == "<stdin>"
    return envelope["diagnostics"]


def test_stdin_that_is_not_utf8_is_an_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    feed(monkeypatch, b"let s = '\xff'\n")
    assert sigil(["fmt", "--stdin"], forward_stdin=True) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("Error: standard input is not valid UTF-8")

    feed(monkeypatch, b"let s = '\xff'\n")
    assert sigil(["fmt", "--stdin", "--format=json"], forward_stdin=True) == 1
    [error] = json_errors(capsys)
    assert error["severity"] == "error"
    assert str(error["message"]).startswith("standard input is not valid UTF-8")


def test_stdin_over_the_size_limit_is_an_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("src.formatter.command.MAX_INPUT_BYTES", 8)
    feed(monkeypatch, "let x = 1\n")

    assert reference_cli(["fmt", "--stdin", "--format=json"]) == 1
    [error] = json_errors(capsys)
    assert error["message"] == "standard input exceeds the 8-byte size limit"


def test_stdin_formatter_failure_is_a_json_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(layout, "_code", lambda line, line_tokens: "let x = 2")
    feed(monkeypatch, "let x = 1\n")

    assert reference_cli(["fmt", "--stdin", "--format=json"]) == 1
    [error] = json_errors(capsys)
    assert error["stage"] == "parser"
    assert "would change its tokens" in str(error["message"])


@pytest.mark.parametrize(
    "arguments",
    [["fmt", "--stdin", "main.sl"], ["fmt", "--format=json", "main.sl"]],
    ids=["stdin-with-paths", "json-without-stdin"],
)
def test_misused_options_exit_2(arguments: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert sigil(arguments) == 2
    assert capsys.readouterr().err.startswith("Error: ")


def test_check_and_diff_are_exclusive() -> None:
    if os.environ.get("SIGIL_STANDALONE_E2E"):
        assert sigil(["fmt", "--check", "--diff"]) == 2
        return
    with pytest.raises(SystemExit) as raised:
        sigil(["fmt", "--check", "--diff"])
    assert raised.value.code == 2
