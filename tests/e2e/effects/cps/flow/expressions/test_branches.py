"""Effectful ternary branches and string template interpolations."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """effect Choice:
    fn pick() -> int32:
        ...
    fn flag() -> bool:
        ...
    fn name() -> string:
        ...

fn choose(flag: bool) -> string & {Choice}:
BODY

fn main() -> None:
    let result: string = handle choose(true):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            return `{first}|{second}`
        effect Choice.flag() => resume false
        effect Choice.name() => resume `n`
    print(result)
"""


def _body(lines: str) -> str:
    return "\n".join(f"    {line}" for line in lines.strip("\n").splitlines())


def _program(body: str) -> str:
    return PROGRAM.replace("BODY", _body(body))


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            "let value: int32 = flag ? perform Choice.pick() : 0\nreturn `{value}`",
            "1|2\n",
            id="declaration",
        ),
        pytest.param(
            "let value: int32 = 7\nvalue := flag ? 0 : perform Choice.pick()\nreturn `{value}`",
            "0\n",
            id="skipped-branch",
        ),
        pytest.param(
            "let text: string = perform Choice.flag() ? `yes` : `{perform Choice.pick()}`\nreturn text",
            "1|2\n",
            id="effectful-condition",
        ),
        pytest.param(
            "return flag ? `p{perform Choice.pick()}` : perform Choice.name()",
            "p1|p2\n",
            id="return",
        ),
        pytest.param(
            "let values: list[int32] = flag ? [perform Choice.pick(), 5] : []\nlet total: int32 = 0\nfor value in values:\n    total := total + value\nreturn `{total}`",
            "6|7\n",
            id="managed",
        ),
        pytest.param(
            "let total: int32 = 10 + (flag ? perform Choice.pick() : 0) * 2\nreturn `{total}`",
            "12|14\n",
            id="nested",
        ),
    ],
)
def test_ternary_branch_performs(tmp_path: Path, body: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: only the chosen ternary branch performs.
    run_with_asan(tmp_path, _program(body), expected)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param("let text: string = `a{perform Choice.pick()}b`\nreturn text", "a1b|a2b\n", id="bare"),
        pytest.param(
            "let base: int32 = 10\nreturn `{base}-{perform Choice.pick() + base}-{perform Choice.name()}`",
            "10-11-n|10-12-n\n",
            id="nested",
        ),
        pytest.param(
            "let text: string = `x`\ntext := `{text}{perform Choice.pick()}`\nreturn text",
            "x1|x2\n",
            id="assignment",
        ),
    ],
)
def test_template_interpolation_performs(tmp_path: Path, body: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: template parts run in order, each resumed branch keeps the earlier ones.
    run_with_asan(tmp_path, _program(body), expected)
