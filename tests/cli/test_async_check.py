"""`sigilc --check` accepts async programs before async code generation exists.

Coverage program: docs/examples/04-expert/21a-async-tasks.sl.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

import src.main as main_module

VALID = """async fn square(value: int32) -> int32:
    return value * value

async fn main() -> None:
    let first = spawn(square(3))
    print(await first)
"""


def run_main(monkeypatch: pytest.MonkeyPatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["sigilc", *args])
    return main_module.main()


def test_check_accepts_a_valid_async_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "tasks.sl"
    source.write_text(VALID)

    assert run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), "--check") == 0
    assert capsys.readouterr().err == ""
    assert not (tmp_path / "build").exists()


def test_check_json_reports_a_discarded_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "tasks.sl"
    source.write_text(VALID.replace("    print(await first)\n", "    square(4)\n"))

    assert run_main(monkeypatch, str(source), "--check", "--format=json") == 0
    [diagnostic] = json.loads(capsys.readouterr().out)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"]) == ("E0309", 6)
    assert diagnostic["message"] == "Task is discarded without running"
    assert diagnostic["help"] == "await it, spawn it, or discard it explicitly with 'let _ = ...'"


def test_check_text_reports_await_outside_async(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "tasks.sl"
    source.write_text(VALID.replace("async fn main", "fn main"))

    assert run_main(monkeypatch, str(source), "--check") == 1
    error = capsys.readouterr().err
    assert "spawn is only valid inside async fn" in error
    assert "await is only valid inside async fn" in error


def test_check_accepts_imported_async_functions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "lib.sl").write_text("export async fn fetch(id: int32) -> int32:\n    return id\n")
    source = tmp_path / "main.sl"
    source.write_text("from lib import fetch\n\nasync fn main() -> None:\n    print(await fetch(1))\n")

    assert run_main(monkeypatch, str(source), "--check") == 0


def test_compiling_async_code_fails_with_a_stable_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "tasks.sl"
    source.write_text(VALID)

    assert run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build")) == 1
    assert capsys.readouterr().err == (
        "Error: LLVM code generation failed: async code generation is not implemented yet (SEP-023)\n"
    )
