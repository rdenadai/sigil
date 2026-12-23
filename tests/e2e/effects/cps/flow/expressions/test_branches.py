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
            "let value: Option[string] = flag ? `{perform Choice.pick()}` : `f`\nreturn value ?? `none`",
            "1|2\n",
            id="option-declaration",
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


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            "let seed: int32 = 0\nreturn match seed:\n    0 => `zero {perform Choice.pick()}`\n    _ => `other`",
            "zero 1|zero 2\n",
            id="match-arm-return",
        ),
        pytest.param(
            "let seed: int32 = 0\nlet text = match seed:\n    0 => `zero {perform Choice.pick()}`\n    _ => `other`\n"
            "return text",
            "zero 1|zero 2\n",
            id="match-arm-declaration",
        ),
        pytest.param(
            "let text: string = `start`\ntext := match flag:\n    true => `t {perform Choice.name()}{perform Choice.pick()}`\n"
            "    _ => `f`\nreturn text",
            "t n1|t n2\n",
            id="match-arm-assignment",
        ),
        pytest.param(
            "match flag:\n    true => print(`s {perform Choice.pick()}`)\n    _ => print(`f`)\nreturn `done`",
            "s 1\ns 2\ndone|done\n",
            id="match-statement-call",
        ),
        pytest.param(
            "let seed: int32 = 0\nreturn match seed:\n    0 => flag ? `t {perform Choice.pick()}` : `f`\n    _ => `other`",
            "t 1|t 2\n",
            id="match-arm-ternary",
        ),
        pytest.param(
            "let seed: int32 = 3\nreturn match seed:\n    n if `{perform Choice.pick()}` == '1' => `one {n}`\n"
            "    _ => `other`",
            "one 3|other\n",
            id="match-guard",
        ),
        pytest.param(
            "let size: int32 = len(`ab {perform Choice.pick() * 10}`)\nreturn `{size}`",
            "5|5\n",
            id="call-argument",
        ),
        pytest.param(
            "if `{perform Choice.pick()}` == '1':\n    return `first`\nreturn `second`",
            "first|second\n",
            id="if-condition",
        ),
        pytest.param(
            "let k: int32 = 0\nloop k < len(`{perform Choice.name()}`):\n    k := k + 1\nreturn `{k}`",
            "1\n",
            id="loop-condition",
        ),
        pytest.param(
            "let describe = lambda x: int32 -> string & {Choice} => match x:\n"
            "    0 => `z {perform Choice.pick()}`\n    _ => `o`\nreturn describe(0)",
            "z 1|z 2\n",
            id="lambda-match-arm",
        ),
        pytest.param(
            "let size: int32 = int32(len(`ab {perform Choice.pick() * 10}`))\nlet k: int32 = 0\n"
            "loop k < int32(len(`{perform Choice.name()}`)):\n    k := k + 1\nreturn `{size} {k}`",
            "5 1|5 1\n",
            id="cast",
        ),
    ],
)
def test_nested_template_interpolation_performs(tmp_path: Path, body: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a template that performs inside a match arm, guard, condition, or call
    # argument binds its parts in order, and each resumed branch completes it with its own values.
    run_with_asan(tmp_path, _program(body), expected)
