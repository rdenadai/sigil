"""A junction of `bool` as the condition of a loop, of a `match` arm or of an assertion."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


# docs/examples/03-advanced/18-junctions.sl: a junction collapses where a condition needs a `bool`.
def test_loops_guards_and_assertions_collapse_a_junction(tmp_path: Path) -> None:
    source = """class Point:
    pub x: int32
    fn new(x: int32):
        self.x = x
    fn above(self, limit: int32) -> bool:
        return self.x > limit
fn size(value: int32, limits: all[int32]) -> string:
    return match value:
        n if limits < n => 'above'
        0 if any(limits > 5, limits > 1) => 'zero'
        _ => 'other'
fn repeat[T](values: any[T], stop: T) -> int32:
    let steps: int32 = 0
    loop values != stop:
        steps := steps + 1
        if steps == 3:
            break
        values := any(stop, stop)
    return steps
fn main() -> None:
    let levels: any[int32] = any(1, 4)
    let i: int32 = 0
    loop levels > i:
        i := i + 1
    print(i)
    let points: all[Point] = all(Point(3), Point(2))
    loop points.above(i - 4) and (i < 9):
        i := i + 1
    print(i)
    print(size(9, all(1, 2)))
    print(size(0, all(2, 3)))
    print(size(0, all(1, 3)))
    print(repeat(any('a', 'b'), 'b'))
    match i:
        6 if levels == 4 => print('six')
        _ => print('not six')
    assert levels == 4
"""
    run_with_asan(tmp_path, source, "4\n6\nabove\nzero\nother\n1\nsix\n")
