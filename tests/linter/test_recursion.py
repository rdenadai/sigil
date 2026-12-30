"""Diagnostics for recursion, alongside docs/examples/04-expert/30d-tail-recursion.sl."""

import json
from pathlib import Path

import pytest

from src.linter import lint_source, LintDiagnostic
from src.linter.config import LintConfig
from tests.cli.legacy_checks import public_command as sigil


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


@pytest.mark.parametrize("condition", ["n and (try stop())", "n or (try stop())"])
def test_optional_propagation_is_an_exit(tmp_path: Path, condition: str) -> None:
    source = f"""fn stop() -> Result[bool, int32]:
    return Err(1)

fn f(n: bool) -> Result[bool, int32]:
    let b = {condition}
    return f(b)
"""
    assert not findings(tmp_path, source, "deny")


def test_short_circuit_keeps_first_call_location(tmp_path: Path) -> None:
    source = """fn f(n: bool) -> bool:
    let b = n and f(false)
    return f(b)
"""
    [item] = findings(tmp_path, source)
    assert (item.line, item.column) == (2, 19)
    assert not findings(tmp_path, source.replace("f(false)", "f(false)  # sigil-lint: allow(unconditional-recursion)"))


@pytest.mark.parametrize("test", ["(n and f(false)) or f(true)", "(n or f(true)) and f(false)"])
def test_both_short_circuit_paths_recur(tmp_path: Path, test: str) -> None:
    [item] = findings(tmp_path, f"fn f(n: bool) -> bool:\n    return {test}\n")
    assert item.line == 2


@pytest.mark.parametrize("pattern", ["true => f(false)\n        false => f(true)", "_ as x => f(x)"])
def test_exhaustive_match_without_bare_wildcard(tmp_path: Path, pattern: str) -> None:
    source = f"""fn f(n: bool) -> int32:
    return match n:
        {pattern}
"""
    [item] = findings(tmp_path, source)
    assert item.line == 3
    assert not findings(tmp_path, source.replace("f(false)", "0").replace("f(x)", "0"))
