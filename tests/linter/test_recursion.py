"""Diagnostics for recursion, alongside docs/examples/04-expert/30d-tail-recursion.sl."""

import json
from pathlib import Path

import pytest

from src.cli import main as sigil
from src.linter import lint_source, LintDiagnostic
from src.linter.config import LintConfig


def findings(tmp_path: Path, function: str, level: str = "warn") -> list[LintDiagnostic]:
    path = tmp_path / "main.sl"
    path.write_text(function + "\nfn main() -> None:\n    print(1)\n")
    config = LintConfig({"unconditional-recursion": level})
    found = lint_source(path.read_text(), path.name, path, config)
    assert all(isinstance(item, LintDiagnostic) for item in found), found
    return [item for item in found if isinstance(item, LintDiagnostic) and item.code == "L0503"]


@pytest.mark.parametrize("prefix", ["", "    decreases n\n"])
def test_one_diagnostic_per_source_function(tmp_path: Path, prefix: str) -> None:
    source = f"""fn f(n: int32) -> int32:
{prefix}    if n == 0:
        return 1 + f(n)
    return f(n - 1)
"""
    [item] = findings(tmp_path, source, "deny")
    assert (item.severity, item.line, item.column) == ("error", 4 if prefix else 3, 20)
    assert not findings(tmp_path, source.replace("1 + f(n)", "1 + f(n)  # sigil-lint: allow(unconditional-recursion)"))


@pytest.mark.parametrize(
    "source",
    [
        "fn f(n: int32) -> int32:\n    return n == 0 ? 0 : f(n - 1)\n",
        "fn f(n: bool) -> bool:\n    return n and f(n)\n",
        "fn f() -> Iterator[int32]:\n    let _ = f()\n    yield 7\n",
        "fn f(f: Callable[int32, int32]) -> int32:\n    return f(1)\n",
        "fn f(n: int32) -> None:\n    if n > 0:\n        f(n - 1)\n",
    ],
)
def test_no_warning_on_possible_return(tmp_path: Path, source: str) -> None:
    assert not findings(tmp_path, source)


def test_json_and_no_fix(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "main.sl"
    source = "fn tick() -> None:\n    print(1)\n    tick()\n\nfn main() -> None:\n    tick()\n"
    path.write_text(source)
    assert sigil(["lint", "--format=json", str(path)]) == 0
    assert "L0503" in json.dumps(json.loads(capsys.readouterr().out))
    assert sigil(["lint", "--fix", str(path)]) == 0
    assert path.read_text() == source
