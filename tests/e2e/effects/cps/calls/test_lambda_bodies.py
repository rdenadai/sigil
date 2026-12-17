"""Local lambdas whose body performs inside a larger expression."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


PROGRAM = """effect Choice:
    fn pick() -> int32:
        ...
    fn name() -> string:
        ...

fn choose(base: int32, tag: string) -> string & {Choice}:
BODY

fn main() -> None:
    let result: string = handle choose(10, `t`):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            return `{first}|{second}`
        effect Choice.name() => resume `n`
    print(result)
"""


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            "let f = lambda x: int32 -> int32 & {Choice} => x + perform Choice.pick()\nreturn `{f(1) + f(2)}`",
            "5|6|6|7\n",
            id="called-twice",
        ),
        pytest.param(
            "let f = lambda x: int32 -> int32 & {Choice} => base * x + perform Choice.pick() * 2\nreturn `{f(1)}`",
            "12|14\n",
            id="captured-scalar",
        ),
        pytest.param(
            "let f = lambda x: int32 -> string & {Choice} => `{tag}{x}{perform Choice.name()}{perform Choice.pick()}`\n"
            "let first: string = f(1)\nreturn `{first}/{f(2)}`",
            "t1n1/t2n1|t1n1/t2n2|t1n2/t2n1|t1n2/t2n2\n",
            id="captured-string",
        ),
    ],
)
def test_lambda_body_performs_inside_expression(tmp_path: Path, body: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a lambda body may perform anywhere in its expression.
    run_with_asan(tmp_path, PROGRAM.replace("BODY", "\n".join(f"    {line}" for line in body.splitlines())), expected)
