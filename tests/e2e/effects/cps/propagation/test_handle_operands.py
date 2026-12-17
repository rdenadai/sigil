"""A `handle` inside an effectful function, as an operand or inside a loop."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_handle_operand_inside_effectful_loop(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: an inner handler runs on each iteration of a resumed loop.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn inner() -> int32 & {Choice}:
    return perform Choice.pick() + perform Choice.pick()

fn choose() -> string & {Choice}:
    let total: int32 = 0
    let label: string = `t`
    for i in 0..3:
        total := total + handle inner():
            effect Choice.pick():
                total := total + 100
                return resume 10
        label := `{label}{i}`
    return `{label}:{total + perform Choice.pick()}`

fn main() -> None:
    let result: string = handle choose():
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            return `{first}|{second}`
    print(result)
""",
        "t012:61|t012:62\n",
    )
