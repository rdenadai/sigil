"""Lint of programs with `comptime`, as docs/examples/04-expert/33-comptime.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.linter.command import lint_source
from src.linter.config import LintConfig
from tests.cli.legacy_checks import public_command as sigil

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


CANDIDATES = """import tables
from tables import power as raised

let count: int64 = 3

pure fn square(x: int64) -> int64:
    return x * x


pure fn same[T](x: T) -> T:
    return x


fn loud(x: int64) -> int64:
    print(x)
    return x


const LOUD = loud(2)
const ONCE: int64 = same(4)
{constants}


fn main() -> None:
    print(square(8))
    let known: int64 = 5
    const fixed: int64 = 6
    const asked = loud(1)
    for index in 0..int32(square(2)):
{body}
"""


@pytest.mark.parametrize(
    ("constants", "body", "expected"),
    [
        ("const A = square(8)", "print(index)", "const A = comptime square(8)"),
        ("const A = 1 + -square(2) * 3", "print(index)", "const A = 1 + -comptime square(2) * 3"),
        ("const A = square( square(2) )", "print(index)", "const A = comptime square( square(2) )"),
        ("const A = square(2) ** 2", "print(index)", "const A = (comptime square(2)) ** 2"),
        (
            "const A = raised(2) + tables.power(3)",
            "print(index)",
            "const A = comptime raised(2) + comptime tables.power(3)",
        ),
        (
            "const A = [square(1),\n    square(2)]",
            "print(index)",
            "const A = [comptime square(1),\n    comptime square(2)]",
        ),
        ("const A = same[int64](8)", "print(index)", "const A = comptime same[int64](8)"),
        ("", "print(square(fixed))", "        print(comptime square(fixed))"),
        ("", "print(square(x=2))", "        print(comptime square(x=2))"),
        ("", "print(`{square(2)}`)", "        print(`{comptime square(2)}`)"),
        ("", "print(square(square(known) + square(2)))", "        print(square(square(known) + comptime square(2)))"),
        # Nothing to report: a value that is not known, effects, a type from the context, or `comptime` itself.
        ("const A = square(count)", "print(square(known) + square(int64(index)))", None),
        ("const A = square(LOUD)", "print(square(asked))", None),
        ("const A = loud(3)", "print(loud(3))", None),
        ("const A: int64 = same(3)", "print(len('abc'))", None),
        ("const A = comptime square(3)", "print(comptime square(square(3)))", None),
        ("const A = int64(2) |> square", "print(int64(3) |> square())", None),
    ],
)
def test_calls_that_can_run_at_compile_time(tmp_path: Path, constants: str, body: str, expected: str | None) -> None:
    (tmp_path / "tables.sl").write_text("export pure fn power(x: int64) -> int64:\n    return x * x\n")
    path = tmp_path / "main.sl"
    source = CANDIDATES.replace("{constants}", constants).replace("{body}", f"        {body}")
    path.write_text(source)
    config = LintConfig({"shadowed-variable": "allow", "unused-import": "allow", "unused-variable": "allow"})
    found = lint_source(source, "main.sl", path, config)
    assert {finding.code for finding in found} <= {"L0401"}, found  # type: ignore[attr-defined]
    assert bool(found) == (expected is not None)
    if expected is None:
        return
    (tmp_path / "sigil.toml").write_text('[package]\nname = "demo"\n\n[lint]\nallow = ["unused-import"]\n')
    assert sigil(["lint", "--fix", str(path)]) == 0
    assert path.read_text() == source.replace(f"        {body}" if not constants else constants, expected)


def test_the_message_names_the_call(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "main.sl"
    path.write_text("fn square(x: int64) -> int64:\n    return x * x\n\n\nexport const SIZE = square(8)\n")
    assert sigil(["lint", str(path)]) == 0
    assert capsys.readouterr().out == (
        "warning[L0401]: this call can run at compile time\n"
        f"  --> {path}:5:21\n"
        "   |\n"
        " 5 | export const SIZE = square(8)\n"
        "   |                     ^^^^^^\n"
        "   = help: write `comptime square(...)`\n"
    )
