"""Loop variables whose names are used again after the loop in functions with effects."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_code_after_a_break_may_reuse_loop_names_with_other_types(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a break from a loop that performs keeps the loop's variables out of
    # the frames of the code after it.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn next(key: string) -> string:
        ...

fn join(left: string, right: string) -> string:
    return `{left}{right}`

fn work() -> string & {Ask}:
    let out: string = ''
    for item in ['k', 'l']:
        out := perform Ask.next(item)
        break
    for item in 'xy':
        out := join(out, perform Ask.next(`{item}`))
        if out.len() > 3:
            break
    loop:
        let item: list[string] = [perform Ask.next('m')]
        out := `{out}{item.len()}`
        break
    for item in 0..2:
        out := join(out, perform Ask.next(`{item}`))
    return out

fn main() -> None:
    let tag: string = input()
    let result: string = handle work():
        effect Ask.next(key) => resume `{key}{tag}`
    print(result)
""",
        "kaxa10a1a\n",
        input_data="a\n",
    )
