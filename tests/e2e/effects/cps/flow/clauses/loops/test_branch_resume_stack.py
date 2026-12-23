"""Clause loops that resume inside a branch, or under an effectful condition, while the computation loops."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

ITERATIONS = 200000

PROGRAM = """effect Choice:
    fn pick() -> VALUE:
        ...

effect Probe:
    fn ask() -> int32:
        ...

fn more(k: int32) -> bool & {Probe}:
    return k < 3

fn choose() -> int32 & {Choice, Probe}:
    let total: int32 = 0
    for i in 0..ITERATIONS:
        let picked: VALUE = perform Choice.pick()
        total := total + MEASURE
    return total

fn route() -> int32 & {Probe}:
    return handle choose():
        effect Choice.pick():
            let tag: string = `v`
            let best: int32 = 0
LOOP
            return best

fn main() -> None:
    let result: int32 = handle route():
        effect Probe.ask() => resume 5
    print(result)
"""

# The managed kind resumes with a string built from a clause local; neither grows with the iteration count.
KINDS = {
    "int32": ("int32", "picked", "k"),
    "string": ("string", "int32(len(picked))", "`{tag}{k}`"),
}

# Each clause run resumes exactly once, with 2 or a two-character string, so the computation returns twice
# its iteration count.
LOOPS = {
    "range-branch": """            for k in 1..3:
                if k == 2:
                    let value: int32 = resume ARGUMENT
                    if value > best:
                        best := value""",
    "condition-branch": """            let k: int32 = 1
            loop k < 3:
                if k == 2:
                    let value: int32 = resume ARGUMENT
                    best := value
                k := k + 1""",
    "effectful-condition": """            let k: int32 = 2
            loop more(k):
                let value: int32 = resume ARGUMENT
                best := value
                break""",
    "effectful-condition-branch": """            let k: int32 = 1
            loop more(k):
                if k == 2:
                    best := resume ARGUMENT
                k := k + 1""",
}


@pytest.mark.parametrize("kind", sorted(KINDS))
@pytest.mark.parametrize("loop", sorted(LOOPS))
def test_clause_loop_branch_resume_keeps_stack_bounded(tmp_path: Path, loop: str, kind: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a resume in a branch of a clause loop waits on the heap, not the stack.
    value, measure, argument = KINDS[kind]
    source = (
        PROGRAM.replace("ITERATIONS", str(ITERATIONS))
        .replace("LOOP", LOOPS[loop].replace("ARGUMENT", argument))
        .replace("VALUE", value)
        .replace("MEASURE", measure)
    )
    run_with_asan(tmp_path, source, f"{2 * ITERATIONS}\n")
