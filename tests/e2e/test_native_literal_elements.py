"""A literal beside a value of type int8 takes the type of the place, in every kind of collection and in a choice.

Coverage program: docs/examples/01-basics/03-primitive-types.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

SOURCE = """\
fn dice() -> int8:
    return 3
fn take(x: list[int8]) -> None:
    print(x)
record R:
    xs: list[int8]
fn ret() -> list[int8]:
    return [dice(), 9]
fn main() -> None:
    let a: list[int8] = [dice(), 9]
    print(a)
    a := [9, dice()]
    print(a)
    let b: set[int8] = {dice(), 9}
    print(len(b))
    let c: map[int8, int8] = {dice(): 9, 4: dice()}
    print(c.get(3, 0) + c.get(4, 0))
    let d: tuple[int8, int8] = (dice(), 9)
    print(d)
    let e: tuple[int8, ...] = (dice(), 9)
    print(e)
    take([9, -dice(), -1])
    print(R { xs: [dice(), 9] })
    let f: list[list[int8]] = [[dice(), 9], [1]]
    print(f)
    let g: Option[list[int8]] = [dice(), 9]
    print(g)
    let h: list[Option[int8]] = [dice(), 9, None]
    print(h)
    let i: Union[string, list[int8]] = [dice(), 9]
    print(i)
    let j: list[Union[int8, string]] = [dice(), 9, 'a']
    print(j)
    let k: list[tuple[int8, string]] = [(dice(), 'a'), (9, 'b')]
    print(k)
    let n = 3
    let l: int8 = n > 2 ? dice() : -4
    print(l)
    let m: int8 = n > 3 ? 4 : -5
    print(m)
    let o: list[int8] = [n > 2 ? dice() : 4, 9, dice() + 1]
    print(o)
    let p: int8 = match n:
        1 => dice()
        _ => 5
    print(p)
    let q: Result[list[int8], string] = Ok([dice(), 9])
    print(q)
    print(ret())
    let r: list[int8] = [...a, 9, ...[dice(), 4]]
    print(r)
"""

EXPECTED = """\
[3, 9]
[9, 3]
2
12
(3, 9)
(3, 9)
[9, -3, -1]
R { xs: [3, 9] }
[[3, 9], [1]]
[3, 9]
[3, 9, None]
[3, 9]
[3, 9, a]
[(3, a), (9, b)]
3
-5
[3, 9, 4]
5
Ok([3, 9])
[3, 9]
[9, 3, 9, 3, 4]
"""


def test_a_literal_beside_a_narrow_value_takes_the_type_of_the_place(tmp_path: Path) -> None:
    run_with_asan(tmp_path, SOURCE, EXPECTED)


OPTIONS = """fn kind(x: Option[int8]) -> int32:
    return match x:
        5 or -1 => 1
        2..=9 => 2
        None => 3
        _ => 0

fn pick(c: bool) -> None:
    let a: Option[int8] = c ? None : 4
    let b: Option[int8] = c ? -7 : None
    let d: Option[int8] = match c:
        true => c ? 1 : None
        _ => None
    print((a, b, d))

fn main() -> None:
    pick(true)
    pick(false)
    for x in -2..=9:
        print(kind(int8(x)))
    print(kind(None))
"""


def test_an_optional_int8_takes_literals_in_arms_and_patterns(tmp_path: Path) -> None:
    kinds = [0, 1, 0, 0, 2, 2, 2, 1, 2, 2, 2, 2, 3]
    expected = ["(None, -7, 1)", "(4, None, None)", *map(str, kinds)]
    run_with_asan(tmp_path, OPTIONS, "\n".join(expected) + "\n")
