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


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        pytest.param(
            """let total: int32 = 0
for k in 1..3:
    total := total + resume k
return total""",
            "23\n",
            id="for-sum",
        ),
        pytest.param(
            """let best: int32 = 0
for k in 1..4:
    let value: int32 = resume k
    if value > best:
        best := value
return best""",
            "13\n",
            id="for-best",
        ),
        pytest.param(
            """let total: int32 = 0
let k: int32 = 0
loop k < 2:
    total := total + resume k
    k := k + 1
return total""",
            "21\n",
            id="loop-sum",
        ),
    ],
)
def test_resume_value_inside_clause_loop(tmp_path: Path, clause: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a clause loop can combine the results of its resumes.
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


def test_long_clause_loop_combines_resume_values(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a clause loop that uses resume values stays stack bounded.
    run_with_asan(
        tmp_path,
        PROGRAM.replace(
            "CLAUSE",
            _clause(
                """let total: int32 = 0
for k in 0..50000:
    total := total + (resume 0) - 10
return total"""
            ),
        ),
        "0\n",
    )


@pytest.mark.parametrize(
    ("loop", "expected"),
    [
        pytest.param("for k in 1..3:", "22\n", id="for"),
        pytest.param("let k: int32 = 0\n            loop k < 3:\n                k := k + 1", "33\n", id="loop"),
    ],
)
def test_clause_loop_binds_resumes_that_perform_again(tmp_path: Path, loop: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: each resumed branch may perform again before its value is bound.
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {{Choice}}:
    let first: int32 = perform Choice.pick()
    let second: int32 = perform Choice.pick()
    return first * 10 + second

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let best: int32 = 0
            {loop}
                let value: int32 = resume k
                if value > best:
                    best := value
            return best
    print(result)
""",
        expected,
    )


TEMPLATES = """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> string & {Choice}:
    let first: int32 = perform Choice.pick()
    return `{first}`

fn main() -> None:
    let result: string = handle choose():
        effect Choice.pick():
CLAUSE
    print(result)
"""


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        pytest.param("return `{resume 1}|{resume 2}`", "1|2\n", id="return"),
        pytest.param("let seen: string = `a`\nseen := `{seen}-{resume 1}`\nreturn seen", "a-1\n", id="assignment"),
        pytest.param("let text: string = `<{resume 3}>`\nreturn text", "<3>\n", id="declaration"),
    ],
)
def test_resume_in_template_interpolation(tmp_path: Path, clause: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: interpolated resumes run in order, each on its own clone.
    run_with_asan(tmp_path, TEMPLATES.replace("CLAUSE", _clause(clause)), expected)
