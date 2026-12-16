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


TWO_EFFECTS = """effect Inner:
    fn pick(n: int32) -> int32:
        ...

effect Outer:
    fn ask(size: int64) -> int32:
        ...
    fn tag(text: string) -> string:
        ...

fn ask(size: int64) -> int32 & {Outer}:
    let answer: int32 = perform Outer.ask(size)
    return answer

fn choose() -> int32 & {Inner}:
    let first: int32 = perform Inner.pick(3)
    let second: int32 = perform Inner.pick(4)
    return first + second

fn route(size: int64, text: string) -> int32 & {Outer}:
    return handle choose():
        effect Inner.pick(n):
            OPERATION
            return resume n

fn main() -> None:
    let text: string = input()
    let size: int64 = 5000000000
    let result: int32 = handle route(size, text):
        effect Outer.ask(size):
            print(size)
            return resume 1
        effect Outer.tag(text) => resume `<{text}>`
    print(result)
"""


@pytest.mark.parametrize(
    ("operation", "expected"),
    [
        ("let answer: int32 = perform Outer.ask(size)", "5000000000\n5000000000\n7\n"),
        ("let answer: int32 = ask(size)", "5000000000\n5000000000\n7\n"),
        (
            "let answer: string = perform Outer.tag(text)\n            print(answer)",
            "<abc>\n<abc>\n7\n",
        ),
    ],
    ids=["int64", "call", "string"],
)
def test_second_outward_operation_keeps_its_argument_type(tmp_path: Path, operation: str, expected: str) -> None:
    # The inner operation takes int32, so its layout cannot describe the outer request.
    run_with_asan(tmp_path, TWO_EFFECTS.replace("OPERATION", operation), expected, input_data="abc\n")
