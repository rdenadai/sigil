from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import src.main as main_module


def run_main(monkeypatch: pytest.MonkeyPatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["sigilc", *args])
    return main_module.main()


def write_program(path: Path) -> Path:
    path.write_text("fn main() -> none:\n    let x: int32 = 1\n")
    return path


def patch_toolchain(monkeypatch: pytest.MonkeyPatch, calls: list[list[str]] | None = None) -> None:
    def fake_run_command(command: list[str], **_: object) -> SimpleNamespace:
        if calls is not None:
            calls.append(command)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(main_module, "run_command", fake_run_command)


def test_missing_file_returns_error_on_stderr(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_main(monkeypatch, "missing.sl") == 1
    captured = capsys.readouterr()
    assert "not found" in captured.err.lower()
    assert captured.out == ""


def test_uppercase_sl_suffix_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "HELLO.SL")

    assert run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build")) == 0
    captured = capsys.readouterr()
    assert "Input file must have a .sl extension" not in captured.out + captured.err


def test_symlink_input_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    target = write_program(tmp_path / "real.sl")
    link = tmp_path / "linked.sl"
    link.symlink_to(target)

    assert run_main(monkeypatch, str(link)) == 1
    captured = capsys.readouterr()
    assert "symlink" in captured.err.lower()


def test_symlink_build_dir_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = write_program(tmp_path / "main.sl")
    target = tmp_path / "actual-build"
    target.mkdir()
    link = tmp_path / "build-link"
    link.symlink_to(target, target_is_directory=True)

    assert run_main(monkeypatch, str(source), "--build-dir", str(link)) == 1
    captured = capsys.readouterr()
    assert "symlink" in captured.err.lower()


def test_cleanup_is_scoped_to_current_artifacts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "main.sl")
    build_dir = tmp_path / "build"
    build_dir.mkdir()
    unrelated = build_dir / "other.ll"
    unrelated.write_text("keep")

    assert run_main(monkeypatch, str(source), "--build-dir", str(build_dir)) == 0

    assert unrelated.read_text() == "keep"
    assert (build_dir / "main.ll").exists()


def test_default_success_output_is_quiet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "main.sl")

    assert run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build")) == 0
    captured = capsys.readouterr()
    assert "Tokens:" not in captured.out
    assert "AST:" not in captured.out
    assert "LLVM IR:" not in captured.out


def test_verbose_prints_stage_dumps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "main.sl")

    assert run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), "--verbose") == 0
    captured = capsys.readouterr()
    assert "Tokens:" in captured.out
    assert "AST:" in captured.out
    assert "LLVM IR:" in captured.out


def test_optimize_flag_runs_opt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    patch_toolchain(monkeypatch, calls)
    source = write_program(tmp_path / "main.sl")

    assert run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), "--optimize") == 0

    assert calls[0][0] == "opt"


def test_run_flag_executes_binary_with_plain_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    patch_toolchain(monkeypatch, calls)
    source = write_program(tmp_path / "main.sl")

    assert run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), "--run") == 0

    assert calls[-1] == [str(tmp_path / "build" / "main")]


def test_run_command_uses_safe_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_run(command: list[str], **kwargs: object) -> SimpleNamespace:
        captured["command"] = command
        captured.update(kwargs)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(main_module.subprocess, "run", fake_run)

    result = main_module.run_command(["tool", "arg"])

    assert result.returncode == 0
    assert captured["command"] == ["tool", "arg"]
    assert captured["capture_output"] is True
    assert captured["timeout"] == 60
    assert captured["check"] is True
