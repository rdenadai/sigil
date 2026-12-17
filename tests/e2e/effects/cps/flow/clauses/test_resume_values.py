"""Handler clauses that use the value of a resume inside a larger expression or a loop."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
CLAUSE
    print(result)
"""


def _clause(lines: str) -> str:
    return "\n".join(f"            {line}" for line in lines.strip("\n").splitlines())


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        pytest.param("return (resume 1) + (resume 2)", "23\n", id="binary"),
        pytest.param(
            """let total: int32 = 0
total := total + resume 1
total := total + resume 2
return total""",
            "23\n",
            id="assignment",
        ),
        pytest.param("print(resume 1)\nreturn 0", "11\n0\n", id="call-argument"),
        pytest.param(
            "let pair = (resume 1, resume 2)\nlet (left, right) = pair\nreturn left * 100 + right", "1112\n", id="tuple"
        ),
        pytest.param("if (resume 1) > 10:\n    return 1\nreturn 0", "1\n", id="condition"),
        pytest.param(
            """let results: list[int32] = []
results.append(resume 1)
results.append(resume 2)
let total: int32 = 0
for value in results:
    total := total * 100 + value
return total""",
            "1112\n",
            id="method-argument",
        ),
    ],
)
def test_resume_inside_expression(tmp_path: Path, clause: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a resumed value can be an operand.
    run_with_asan(tmp_path, PROGRAM.replace("CLAUSE", _clause(clause)), expected)


def test_operand_before_resume_keeps_evaluation_order(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: an operand read before a resume ignores later handler writes.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    let second: int32 = perform Choice.pick()
    return first + second

fn route() -> int32:
    let count: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            count := count + 1
            return count * 100 + resume count
    return result

fn main() -> None:
    print(route())
""",
        "303\n",
    )
