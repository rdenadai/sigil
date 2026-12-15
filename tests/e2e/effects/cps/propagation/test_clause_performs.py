"""Handler clauses that perform effects for an outer handler."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

SOURCE = """effect Choice:
    fn pick() -> int32:
        ...
    fn scale(n: int32) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: int32 = perform Choice.pick()
    return value

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.pick():
CLAUSE
        effect Choice.scale(n) => resume n

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.pick() => resume 1
        effect Choice.scale(n) => resume n * 10
    print(result)
"""


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        pytest.param(
            ("let outer: int32 = perform Choice.pick()", "print(outer)", "return resume outer + 2"),
            "1\n3\n",
            id="same-operation",
        ),
        pytest.param(
            ("let outer: int32 = perform Choice.scale(7)", "return resume outer + 2"), "72\n", id="other-operation"
        ),
        pytest.param(
            ("let inner: int32 = resume 5", "let outer: int32 = perform Choice.scale(inner)", "return outer + 1"),
            "51\n",
            id="after-resume",
        ),
        pytest.param(
            (
                "let outer: int32 = perform Choice.pick()",
                "let first: int32 = resume outer",
                "let second: int32 = resume outer + 1",
                "return first * 10 + second",
            ),
            "12\n",
            id="multishot",
        ),
        pytest.param(("let outer: int32 = perform Choice.pick()", "abort outer + 40"), "41\n", id="abort"),
        pytest.param(("return resume perform Choice.scale(3)",), "30\n", id="resume-argument"),
    ],
)
def test_complete_handler_clause_performs_outward(tmp_path: Path, clause: tuple[str, ...], expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: covering every operation does not close the clauses.
    body = "\n".join(f"            {line}" for line in clause)
    run_with_asan(tmp_path, SOURCE.replace("CLAUSE", body), expected)
