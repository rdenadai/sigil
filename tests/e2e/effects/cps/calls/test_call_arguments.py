"""Call statements whose arguments perform an operation."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_call_statement_arguments_perform(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: each resumed branch keeps the arguments evaluated before it.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn name() -> string:
        ...

fn report(count: int32, value: int32) -> None:
    print(count * 10 + value)

fn choose() -> int32 & {Choice}:
    let names: list[string] = []
    for i in 0..3:
        names.append(perform Choice.name())
    report(len(names), perform Choice.pick())
    return len(names)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.name() => resume `n`
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "31\n32\n6\n",
    )
