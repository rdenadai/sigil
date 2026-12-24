"""The values of number literals in `any` and `all` (docs/examples/03-advanced/18-junctions.sl)."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """const LIMITS: any[int64] = any(1, 2)

record Pair:
    ends: any[float64, int64]

class Scale:
    pub factor: float64 = 0.1
    pub steps: any[int64] = any(1)

    pub fn is_at(x: float64) -> bool:
        return x == self.factor

fn small(x: int8) -> int8:
    return x

fn half(x: Option[float64]) -> float64:
    return (x ?? 1.0) / 2.0

fn back() -> any[float32]:
    return any(1, 3000000000, 0.5)

pure fn chosen(x: int64) -> bool:
    return x == any(4, 6)

const FIXED = comptime chosen(6)

fn main() -> None:
    let x: int64 = 3
    print(x == any(any(3, 4), all(3, 4), 5))
    print(any(1, 2) + any(x, x))
    print(small(any(1, -7)))
    print(back())
    print(Pair { ends: any(1, 0.1) }.ends)
    let scale = Scale()
    print(scale.is_at(any(0.1, 1)))
    print(scale.steps + 1)
    print(scale.factor == any(0.1, 1))
    print(half(any(0.1, 4)))
    print(LIMITS == 2)
    print(int64(5) - any(1, 2))
    print(-x == any(-3, 3))
    let row: list[float64] = [0.1, 0.25]
    print(any(0.1, 0.2) in row)
    print(any(0.1, 0.2) in [0.1])
    print(any(3, 4) in [x])
    let either: Union[float64, string] = 0.1
    print(either == any(0.1, 'x'))
    print(FIXED)
    if x == any(2, 3):
        print('listed')
    let kept: list[any[float64]] = [any(0.1), any(1)]
    print(kept)
"""

EXPECTED = """any(any(true, false), all(true, false), false)
any(4, 4, 5, 5)
any(1, -7)
any(1, 3e+09, 0.5)
any(1, 0.1)
any(true, false)
any(2)
any(true, false)
any(0.05, 2)
any(false, true)
any(4, 3)
any(true, false)
any(true, false)
any(true, false)
any(true, false)
any(true, false)
true
listed
[any(0.1), any(1)]
"""


@pytest.mark.parametrize("optimize", [False, True])
def test_literals_have_the_exact_value_of_the_adapted_type(tmp_path: Path, optimize: bool) -> None:
    run_with_asan(tmp_path, PROGRAM, EXPECTED, optimize=optimize)
