"""`finally` under an abort that follows earlier resumes of an outer clause."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_abort_after_resumes_runs_finally_once_per_continuation_copy(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: the first resumed branch completes and runs its cleanup; the abort then
    # discards the second branch and the original frame, and each runs cleanup once.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

effect Limit:
    fn check(value: int32) -> int32:
        ...

fn guarded() -> int32 & {Choice, Limit}:
    let label: string = `guarded`
    try:
        let picked: int32 = perform Choice.pick()
        if picked == 2:
            return perform Limit.check(picked)
        return picked
    finally:
        print(`{label} cleanup`)

fn main() -> None:
    let stopped: int32 = handle guarded():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Limit.check(value) => abort -value
    print(stopped)
""",
        "guarded cleanup\nguarded cleanup\nguarded cleanup\n-2\n",
    )
