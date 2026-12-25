"""Number literals beside values of another type at run time (docs/examples/03-advanced/20-generics.sl)."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_a_literal_has_the_precision_of_the_value_beside_it(tmp_path: Path) -> None:
    # A float32 holds neither 0.1 as a float64 does, nor 16777217.
    run_with_asan(
        tmp_path,
        """import std.numbers.math as math

record Pair[T]:
    a: T
    b: T

class Box[T]:
    pub a: T
    pub b: T
    fn new(a: T, b: T) -> None:
        self.a = a
        self.b = b
    fn swap(self, a: T) -> T:
        return a
    fn pick[U](self, a: U, b: U) -> U:
        return a

class Sub(Box[float64]):
    fn new(a: float64) -> None:
        super(a, 1)

fn first[T](a: T, b: T) -> T:
    return a

async fn later[T](a: T, b: T) -> T:
    return a

fn apply[T](a: T, b: T, f: Callable[T, T]) -> T:
    return f(a)

async fn main() -> None:
    let x: float64 = 2.5
    let l: int64 = 9
    let s: int8 = 7
    print(first(0.1, x))
    print(first(16777217, x))
    print(first(-0.1, x) + first(0.1 + 0.2, x))
    print(first(1 + 2, x))
    print(first(3, l) + 5000000000)
    print(first(true ? 3 : 4, l) + 5000000000)
    print(first(-128, s))
    print(first(100 + 27, s))
    print(min(math.INFINITY, 0.1))
    print(max(0.1, -math.INFINITY))
    print(min(16777217, x) + max(16777217, x))
    print(min(l, 3))
    print(first([0.1, 1], [x]))
    print(first((0.1, 1), (x, l)))
    print(first({'a': 0.1}, {'a': x}))
    print(first([1, 2], [s]))
    let p = Pair { a: 0.1, b: x }
    print(`{p.a} {p.b}`)
    let q = Pair { a: 16777217, b: x }
    print(`{q.a} {q.b}`)
    let b = Box(16777217, x)
    print(`{b.a} {b.swap(0.1)} {b.pick(0.1, x)}`)
    print(Sub(3).pick(1, s))
    print(await later(0.1, x))
    print(apply(0.1, x, lambda v => v * 2))
    print(0.1 |> first(x))
    print(x |> max(16777217))
    print(first(3, 5000000000))
    let chosen = first(match l:
        1 => 16777217
        _ => -0.1
    , x)
    print(chosen)
    let wide: float64 = -(match l:
        1 => 1.0
        _ => 16777217
    )
    print(wide)
    let least: int8 = -(l > 1 ? 128 : 4)
    let small: int8 = -(match l:
        1 => 1
        _ => l > 5 ? 128 : 2
    )
    print(`{least} {small} {first(-(l > 1 ? 128 : 4), s)} {first(-(l > 1 ? 0.1 : 4), x)} {- -(l > 1 ? 3 : 4)}`)
""",
        """\
0.1
16777217
0.20000000000000004
3
5000000003
5000000003
-128
127
0.1
0.1
16777219.5
3
[0.1, 1]
(0.1, 1)
{a: 0.1}
[1, 2]
0.1 2.5
16777217 2.5
16777217 0.1 0.1
1
0.1
0.2
0.1
16777217
3
-0.1
-16777217
-128 -128 -128 -0.1 3
""",
    )
