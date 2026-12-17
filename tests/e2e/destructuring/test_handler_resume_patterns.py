"""Destructured resume results in handler clauses for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """record Pair:
    label: string
    count: int32

effect Ask:
    fn text() -> string:
        ...

fn run() -> RESULT & {Ask}:
    let text = perform Ask.text()
    return VALUE

fn main() -> None:
    let result = handle run():
        effect Ask.text():
            CLAUSE
    print(OUTPUT)
"""


def _program(result: str, value: str, clause: str, output: str) -> str:
    replacements = {"RESULT": result, "VALUE": value, "CLAUSE": clause, "OUTPUT": output}
    source = PROGRAM
    for key, text in replacements.items():
        source = source.replace(key, text)
    return source


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        ("let (label, count) = resume `a{1}`\n            return (`{label}!`, count + 1)", "[a1!, 3]\n"),
        (
            "let (first, ...rest) = resume `a{1}`\n            let (second, ...ignored) = resume `b{2}`\n"
            "            return (`{first}{second}`, 0)",
            "[a1b2, 0]\n",
        ),
        (
            "let label = `old{0}`\n            let count = 0\n            (label, count) := resume `a{1}`\n"
            "            return (label, count)",
            "[a1, 2]\n",
        ),
        ("let (first, second) = (resume `a{1}`, resume `b{2}`)\n            return second", "[b2, 2]\n"),
        (
            "let wanted = true\n            if wanted:\n                let (label, count) = resume `a{1}`\n"
            "                return (label, count)\n            else:\n                let (other, _) = resume `b{2}`\n"
            "                return (other, 0)",
            "[a1, 2]\n",
        ),
    ],
)
def test_clause_destructures_resumed_tuple(tmp_path, clause, expected):
    run_asan(tmp_path, _program("tuple[string, int32]", "(text, 2)", clause, "result"), expected)


def test_clause_destructures_resumed_record(tmp_path):
    clause = "let Pair { label, count } = resume `a{1}`\n            return Pair { label: `{label}!`, count: count }"
    run_asan(tmp_path, _program("Pair", "Pair { label: text, count: 2 }", clause, "result.label"), "a1!\n")


def test_clause_destructures_resumed_value_with_pure_element(tmp_path):
    clause = "let (label, bonus) = (resume `a{1}`, 3)\n            return `{label}{bonus}`"
    run_asan(tmp_path, _program("string", "text", clause, "result"), "a13\n")
