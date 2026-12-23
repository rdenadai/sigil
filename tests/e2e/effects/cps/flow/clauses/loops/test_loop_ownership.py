"""Managed clause locals that a loop assigns, hides or skips with `continue` and `break`."""

from pathlib import Path
from textwrap import indent

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20-effects.sl: a clause may resume in a loop; the last `resume` gives the result here.
SOURCE = """effect Ask:
    fn next(key: string) -> string:
        ...

effect Out:
    fn get(key: string) -> string:
        ...

fn work(tag: string) -> string & {Ask}:
    let first: string = perform Ask.next(tag)
    return `{first}.`

fn run(tag: string) -> string & {Out}:
    return handle work(tag):
        effect Ask.next(key):
            let last: string = `{key}o`
BODY
            return resume last

fn main() -> None:
    let tag: string = input()
    let resumed: string = handle run(tag):
        effect Out.get(key) => resume `{key}v`
    print(resumed)
    let aborted: string = handle run(tag):
        effect Out.get(key) => abort `{key}!`
    print(aborted)
"""


@pytest.mark.parametrize(
    ("body", "resumed", "aborted"),
    [
        pytest.param("for i in 0..2:\n    last := `{last}{i}`\n    resume last", "ao01.", None, id="assign"),
        pytest.param(
            "for i in 0..2:\n    if i == 1:\n        last := `{last}{i}`\n    resume last", "ao1.", None, id="branch"
        ),
        pytest.param(
            "for i in 0..3:\n    let got: string = perform Out.get(last)\n    if i == 1:\n        continue\n"
            "    last := `{last}{got}`",
            "aoaovaoaovv.",
            "ao!",
            id="outer-perform",
        ),
        pytest.param(
            "let count: int32 = 0\nloop count < 3:\n    count += 1\n    if count == 1:\n        continue\n"
            "    last := `{last}{count}`\n    if count == 3:\n        break\n    resume last",
            "ao23.",
            None,
            id="condition",
        ),
        pytest.param(
            "for item in [key, 'b']:\n    if item == key:\n        continue\n    resume item", "ao.", None, id="skip"
        ),
        pytest.param(
            "for last in [key, 'b']:\n    if last == key:\n        continue\n    resume last", "ao.", None, id="hide"
        ),
        pytest.param(
            "for last in [key, 'b']:\n    resume last\n    if last == key:\n        break", "ao.", None, id="hide-break"
        ),
    ],
)
def test_clause_loop_owns_the_locals_it_changes(tmp_path: Path, body: str, resumed: str, aborted: str | None) -> None:
    source = SOURCE.replace("BODY", indent(body, " " * 12))
    run_with_asan(tmp_path, source, f"{resumed}\n{aborted or resumed}\n", input_data="a\n")
