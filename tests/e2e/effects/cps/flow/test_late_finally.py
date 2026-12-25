"""`finally` of a `try` that begins after an earlier `perform`, with code after a branch or a loop that performs."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20-effects.sl: a last `resume` runs the cleanup once, and so does an abort.
SOURCE = """effect Ask:
    fn next(key: string) -> string:
        ...

fn work(tag: string) -> string & {Ask}:
    let first: string = perform Ask.next('u')
    let out: string = 'o'
    try:
        BODY
        out := `{out}{first}`
        return out
    finally:
        print(`finally {out}`)

fn main() -> None:
    let tag: string = input()
    let resumed: string = handle work(tag):
        effect Ask.next(key) => resume `{key}{tag}`
    print(resumed)
    let aborted: string = handle work(tag):
        effect Ask.next(key):
            if key == 'u':
                return resume key
            return abort 'aborted'
    print(aborted)
"""


@pytest.mark.parametrize(
    ("body", "state"),
    [
        ("if tag == 'a':\n            out := perform Ask.next('w')", "waua"),
        ("match tag:\n            'a' => print(perform Ask.next('w'))\n            _ => print(tag)", None),
        ("for i in 0..2:\n            out := perform Ask.next(`{i}`)", "1aua"),
        ("for item in [tag, tag]:\n            out := perform Ask.next(item)", "aaua"),
        ("for item in 'xy':\n            out := perform Ask.next(`{item}`)", "yaua"),
        ("loop out.len() < 3:\n            out := `{out}{perform Ask.next('w')}`", "owaua"),
    ],
)
def test_finally_runs_once_after_a_branch_or_loop(tmp_path: Path, body: str, state: str | None) -> None:
    printed = "" if state is not None else "wa\n"
    state = state or "oua"
    run_with_asan(
        tmp_path,
        SOURCE.replace("BODY", body),
        f"{printed}finally {state}\n{state}\nfinally o\naborted\n",
        input_data="a\n",
    )
