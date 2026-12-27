"""Exercise temporary class instances during native compile-time evaluation."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_comptime_runs_constructor_and_inherited_methods(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        """export class Counter:
    current: int64

    fn new(current: int64):
        self.current = current

    pub fn add(value: int64 = 1) -> None:
        self.current += value

    pub fn total() -> int64:
        return self.current
""",
        encoding="utf-8",
    )
    (tmp_path / "counters.sl").write_text(
        """from base import Counter

const START_SCALE: int64 = 2

class DoubleCounter(Counter):
    fn new(current: int64):
        super(current * START_SCALE)

export fn measure(value: int64) -> int64:
    let counter = DoubleCounter(value)
    let sibling = counter
    sibling.add()
    sibling.add(value=3)
    return counter.total()
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        """import counters

const VALUE = comptime counters.measure(4)

fn main() -> None:
    print(VALUE)
""",
        encoding="utf-8",
    )

    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "12\n", "")
