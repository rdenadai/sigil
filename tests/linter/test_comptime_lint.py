"""Lint of programs with `comptime`, as docs/examples/04-expert/32-comptime.sl."""

from __future__ import annotations

from pathlib import Path

from src.linter.command import lint_source
from src.linter.config import LintConfig

SOURCE = """fn square(x: int64) -> int64:
    return x * x


const SIZE = comptime square(2)


fn main() -> None:
    let values: array[int64, SIZE] = ![1, 2, 3, 4]
    let unused = 1
    print(values)
"""


def test_a_program_that_was_never_built_is_linted(tmp_path: Path) -> None:
    path = tmp_path / "main.sl"
    path.write_text(SOURCE)
    found = lint_source(SOURCE, "main.sl", path, LintConfig({"pure-candidate": "warn"}))
    assert sorted(finding.rule for finding in found) == ["pure-candidate", "unused-variable"]  # type: ignore[attr-defined]
    assert [entry.name for entry in tmp_path.iterdir()] == ["main.sl"]
