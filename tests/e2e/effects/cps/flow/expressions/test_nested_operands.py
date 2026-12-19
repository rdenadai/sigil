"""Operands that perform below another operator, for docs/examples/04-expert/20-effects.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEADER = """effect Ask:
    fn get(value: int32) -> int32:
        ...

record Note:
    text: string
    size: int32

fn size(value: int32) -> int32:
    return value

fn failing() -> Result[int32, string]:
    return Err('failed')

"""

MAIN = """
fn run() -> None:
    let result = handle work():
        effect Ask.get(value):
            print(value)
            return resume value
    match result:
        Ok(value) => print(value)
        _ => print('error')

fn main() -> None:
    run()
    run()
"""


def run_body(tmp_path: Path, body: str, expected: str) -> None:
    lines = "".join(f"    {line}\n" for line in body.splitlines())
    source = f"{HEADER}fn work() -> Result[int32, string] & {{Ask}}:\n{lines}    return Ok(0)\n{MAIN}"
    run_with_asan(tmp_path, source, (expected + "0\n") * 2)


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("2 + (perform Ask.get(1)) * 3", "1\n5\n"),
        ("not ((perform Ask.get(1)) > 3)", "1\ntrue\n"),
        ("-((perform Ask.get(1)) * 2)", "1\n-2\n"),
        ("(perform Ask.get(1)) * 2 + (perform Ask.get(2)) * 3", "1\n2\n8\n"),
        ("[perform Ask.get(3)] |> len()", "3\n1\n"),
        ("1 + (perform Ask.get(3) |> _ * 2)", "3\n7\n"),
    ],
)
def test_a_performing_operand_below_another_operator(tmp_path: Path, expression: str, expected: str) -> None:
    run_body(tmp_path, f"print({expression})", expected)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            "try:\n    let value = try failing()\ncatch Err(error):\n    print(`{error}{1 + perform Ask.get(3)}`)",
            "3\nfailed4\n",
        ),
        ("try:\n    print(`{1 + perform Ask.get(1)}{2}`)\nfinally:\n    size(1)", "1\n22\n"),
        ("assert len(`{perform Ask.get(1)}`) == 1\nprint('ok')", "1\nok\n"),
        ("let note = Note { text: `a{perform Ask.get(1)}`, size: 2 }\nprint(note.text)", "1\na1\n"),
    ],
    ids=["catch", "protected", "assert", "record"],
)
def test_a_performing_template_inside_a_statement(tmp_path: Path, body: str, expected: str) -> None:
    run_body(tmp_path, body, expected)
