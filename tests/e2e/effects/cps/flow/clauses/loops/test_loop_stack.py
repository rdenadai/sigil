"""Clause loops that resume while the computation itself loops."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for i in 0..ITERATIONS:
        total := total + perform Choice.pick()
    return total

fn main() -> None:
    let calls: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            calls := calls + 1
            let best: int32 = 0
LOOP
            return best
    print(`{calls} {result}`)
"""

LOOPS = {
    "range": """            for k in 1..2:
                let value: int32 = resume k
                if value > best:
                    best := value""",
    "condition": """            let k: int32 = 1
            loop k < 2:
                let value: int32 = resume k
                if value > best:
                    best := value
                k := k + 1""",
}


@pytest.mark.parametrize("loop", sorted(LOOPS))
@pytest.mark.parametrize("iterations", [3, 50000])
def test_clause_loop_resume_keeps_stack_bounded(tmp_path: Path, loop: str, iterations: int) -> None:
    # docs/examples/04-expert/20-effects.sl: each clause run waits for its resume on the heap, not the stack.
    run_with_asan(
        tmp_path,
        PROGRAM.replace("ITERATIONS", str(iterations)).replace("LOOP", LOOPS[loop]),
        f"{iterations} {iterations}\n",
    )
