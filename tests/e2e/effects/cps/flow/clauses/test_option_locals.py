"""Handler clause locals that hold an optional record or class."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_clause_reads_optional_record_and_class_locals(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: optional access on clause locals across two resumes.
    run_with_asan(
        tmp_path,
        """record Point:
    x: int32
    y: int32

class Counter:
    count: int32 = 4
    label: string = 'c'

effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let counter: Option[Counter] = Counter()
            let point: Option[Point] = Point { x: 1, y: 2 }
            let missing: Option[Point] = None
            let first: int32 = resume (counter?.count ?? 0) + (point?.x ?? 0)
            let second: int32 = resume missing?.y ?? 7
            return first * 10 + second
    print(result)
""",
        "57\n",
    )
