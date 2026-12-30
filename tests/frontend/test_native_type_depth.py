"""The adapter and standalone analyzer obey the parser's depth limit."""

import json
from pathlib import Path
import sys

import pytest

from src.cli.command import main
from tests.frontend.native_check import run_check


@pytest.mark.e2e
@pytest.mark.parametrize("depth", [500, 1100, 2100])
def test_deep_option_annotations(
    native_check_binary: Path,
    tmp_path: Path,
    depth: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    entry = tmp_path / "main.sl"
    annotation = "Option[" * depth + "int32" + "]" * depth
    entry.write_text(f"fn main() -> None:\n    let x: {annotation} = None\n")
    standalone = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert standalone.returncode == 0, standalone.stderr
    diagnostics = json.loads(standalone.stdout)["diagnostics"]
    if depth == 2100:
        [error] = diagnostics
        assert (error["code"], error["line"]) == ("E0415", 2)
    else:
        assert diagnostics == []

    # A previous Python reference run may already have raised this process's recursion limit.
    monkeypatch.setenv("SIGIL_NATIVE_FRONTEND", str(native_check_binary))
    previous = sys.getrecursionlimit()
    try:
        sys.setrecursionlimit(1000)
        assert main(["check", "--format=json", str(entry)]) == 0
        assert sys.getrecursionlimit() == 1000
        assert json.loads(capsys.readouterr().out)["diagnostics"] == diagnostics
    finally:
        sys.setrecursionlimit(previous)
