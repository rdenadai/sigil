"""Exercise the CLI with the Sigil frontend and the Python implementation disabled."""

import json
import os
from pathlib import Path

import pytest

from src import main as compiler
from src import module_compiler
from src.analyzer import SemanticAnalyzer
from src.cli.command import main
from src.lexer import Lexer
from src.parser import Parser


@pytest.fixture
def native_frontend(monkeypatch: pytest.MonkeyPatch) -> None:
    binary = os.environ.get("SIGIL_NATIVE_FRONTEND")
    if binary is None:
        pytest.skip("requires an optimized Sigil frontend executable")
    assert Path(binary).is_file()

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("the CLI called the Python frontend")

    monkeypatch.setattr(Lexer, "tokenize", forbidden)
    monkeypatch.setattr(Parser, "parse", forbidden)
    monkeypatch.setattr(SemanticAnalyzer, "analyze", forbidden)
    monkeypatch.setattr(compiler, "analyze_module_graph", forbidden)
    monkeypatch.setattr(module_compiler, "analyze_module_graph", forbidden)


def test_native_check_does_not_create_files(
    native_frontend: None, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    helper = tmp_path / "helpers.sl"
    source.write_text("from helpers import value\nfn main():\n    print(value())\n")
    helper.write_text("export fn value() -> int32:\n    return 42\n")

    assert main(["check", "--format=json", str(source)]) == 0
    assert json.loads(capsys.readouterr().out)["diagnostics"] == []
    assert set(tmp_path.iterdir()) == {source, helper}


@pytest.mark.parametrize(
    ("contents", "line", "code", "stage"),
    [
        ("fn main():\n    let n: bool = 1\n", 2, "E0300", "analyzer"),
        ("fn main():\n    let n =\n", 2, None, "parser"),
        ('fn main():\n    print("hello")\n', 2, None, "lexer"),
    ],
)
def test_native_check_diagnostics(
    native_frontend: None,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    contents: str,
    line: int,
    code: str | None,
    stage: str,
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(contents)

    assert main(["check", "--format=json", str(source)]) == 0
    diagnostics = json.loads(capsys.readouterr().out)["diagnostics"]
    assert diagnostics
    assert {(item["stage"], item["code"], item["line"]) for item in diagnostics} == {(stage, code, line)}


@pytest.mark.e2e
def test_native_run_with_module(native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text("from arithmetic import add_one\nfn main():\n    print(add_one(41))\n")
    (tmp_path / "arithmetic.sl").write_text("export fn add_one(n: int32) -> int32:\n    return n + 1\n")
    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert captured.out == "42\n"
    assert captured.err == ""
