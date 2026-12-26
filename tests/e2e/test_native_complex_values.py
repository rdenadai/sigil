"""Complex values in the methods that every type has, for docs/examples/03-advanced/16j-arithmetic-protocols.sl.

A complex variable points to its two parts, and nothing counts the references, so each owner has a copy.
"""

from __future__ import annotations

import re
from fractions import Fraction
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

METHODS = """fn make(x: float64) -> complex:
    return complex(x, 1.0)
fn main() -> None:
    let z = 1i
    let w = 2 + 1i
    print(z.equals(2i))
    print(z.equals(w))
    print(z.equals(z))
    print(z.equals(make(0.0)))
    print(make(1.0).equals(make(1.0)))
    print((1i).equals(1i))
    print(z.equals(z + 0i))
    print(z.add(w))
    print(z.subtract(make(3.0)))
    print(make(1.0).multiply(w))
    print(w.divide(z))
    print(w.negate())
    print(make(2.0).negate())
    print(z.hash() == hash(1i))
    print(hash(make(1.0)) == hash(make(1.0)))
    print(z.clone())
    print(clone(make(1.0)))
    print(clone(1i))
    print(z.to_string())
    print(make(2.0).to_string())
    print(`{z} {make(1.0)} {z + w}`)
    print(z.add(2i).multiply(w).equals(z))
    print(z)
    print(w)
"""

METHODS_OUTPUT = """\
false
false
true
true
true
true
true
2+2i
-3+0i
1+3i
1-2i
-2-1i
-2-1i
true
true
0+1i
1+1i
0+1i
0+1i
2+1i
0+1i 1+1i 2+2i
false
0+1i
2+1i
"""

BOUNDS = """fn same[T: Equatable](x: T, y: T) -> bool:
    return x.equals(y) and x == y
fn total[T: Addable](x: T, y: T) -> T:
    return x.add(y) + y
fn less[T: Subtractable](x: T, y: T) -> T:
    return x.subtract(y) - y
fn times[T: Multipliable](x: T, y: T) -> T:
    return x.multiply(y) * y
fn over[T: Divisible](x: T, y: T) -> T:
    return x.divide(y) / y
fn minus[T: Negatable](x: T) -> T:
    return x.negate()
fn copy[T: Cloneable](x: T) -> T:
    return clone(x)
fn copy2[T: Cloneable](x: T) -> T:
    return x.clone()
fn text[T: Stringable](x: T) -> string:
    return x.to_string()
fn code[T: Hashable](x: T) -> bool:
    return x.hash() == hash(x)
fn zero[T: Default]() -> T:
    return T.default()
fn make(x: float64) -> complex:
    return complex(x, 1.0)
fn main() -> None:
    let z = 1i
    print(same(z, z))
    print(same(1i, 1i))
    print(same(z, make(0.0)))
    print(total(z, 2i))
    print(total(make(1.0), z))
    print(less(z, 2i))
    print(times(make(1.0), z))
    print(over(z, 2i))
    print(minus(z))
    print(minus(make(1.0)))
    print(copy(z))
    print(copy2(make(1.0)))
    print(text(z))
    print(text(make(1.0)))
    print(code(z))
    print(code(make(1.0)))
    print(zero[complex]())
"""

BOUNDS_OUTPUT = """\
true
true
true
0+5i
1+3i
0-3i
-1-1i
0-0.25i
0-1i
-1-1i
0+1i
1+1i
0+1i
1+1i
true
true
0+0i
"""

CONTAINERS = """@derive(Addable, Subtractable, Negatable)
record P:
    z: complex
    n: int32
record Q:
    p: P
    name: string
fn make() -> P:
    return P { z: 1i, n: 1 }
fn pair() -> tuple[complex, int32]:
    return (1i, 1)
fn some(n: int32) -> Option[complex]:
    return n > 0 ? 1i : None
fn same[T: Equatable](x: T, y: T) -> bool:
    return x.equals(y) and x == y
fn main() -> None:
    let p = P { z: 1i, n: 1 }
    print(p.equals(P { z: 1i, n: 1 }))
    print(p.equals(make()))
    print(make().equals(p))
    print(same(p, make()))
    print(p == make())
    print(p.hash() == hash(make()))
    print(p.clone())
    print(p.add(make()))
    print(p + p)
    print(p.subtract(p))
    print(p.negate())
    let q = Q { p: p, name: `x{p}` }
    print(q.equals(Q { p: make(), name: 'x' }))
    print(q.clone())
    print(q.hash() == hash(q))
    let t = (1i, 1)
    print(t.equals((1i, 1)))
    print(t.equals(pair()))
    print(pair().equals(t))
    print(same(t, pair()))
    print(t.hash() == hash(pair()))
    print(t.clone())
    print(t.to_string())
    let o = some(1)
    print(o.equals(some(1)))
    print(o.equals(some(0)))
    print(o.equals(1i))
    print(same(o, some(0)))
    print(o.clone())
    print(o.hash() == hash(some(1)))
    let r: Result[complex, string] = Ok(1i)
    print(r.equals(Ok(1i)))
    print(r.clone())
    print(same(r, r))
    let u: Union[complex, string] = 1i
    print(u.equals(1i))
    print(u.equals('a'))
    print(u.clone())
    print(same(u, u))
    let n: Union[tuple[complex, int32], string] = (1i, 1)
    print(n.equals((1i, 1)))
    print(n.clone())
    print(p)
"""

CONTAINERS_OUTPUT = """\
true
true
true
true
true
true
P { z: 0+1i, n: 1 }
P { z: 0+2i, n: 2 }
P { z: 0+2i, n: 2 }
P { z: 0+0i, n: 0 }
P { z: 0-1i, n: -1 }
false
Q { p: P { z: 0+1i, n: 1 }, name: xP { z: 0+1i, n: 1 } }
true
true
true
true
true
true
(0+1i, 1)
(0+1i, 1)
true
false
true
false
0+1i
true
true
Ok(0+1i)
true
true
false
0+1i
true
true
(0+1i, 1)
P { z: 0+1i, n: 1 }
"""

OBJECTS = """class Box:
    pub z: complex
    pub fn new(self, z: complex) -> None:
        self.z = z
    pub fn equals(self, other: Self) -> bool:
        return self.z.equals(other.z)
    pub fn hash(self) -> int64:
        return self.z.hash()
    pub fn clone(self) -> Self:
        return Box(self.z)
    pub fn to_string(self) -> string:
        return `<{self.z}>`
fn main() -> None:
    let b = Box(1i)
    let c = Box(1i)
    print(b == c)
    print(b.equals(Box(2i)))
    let t = (1i, b)
    print(t == (1i, c))
    print(t.equals((1i, c)))
    print(t.equals((1i, Box(1i))))
    print(t.hash() == hash((1i, c)))
    print(t.clone())
    print(t)
    print(t.to_string())
    let o: Option[tuple[complex, Box]] = (1i, b)
    print(o == (1i, c))
    print(o.equals(o))
    print(o)
    print((1i, 'a').equals((1i, 'a')))
"""

OBJECTS_OUTPUT = """\
true
false
true
true
true
true
(0+1i, <0+1i>)
(0+1i, <0+1i>)
(0+1i, <0+1i>)
true
true
(0+1i, <0+1i>)
true
"""

GENERICS = """class Cell[T: Equatable & Hashable & Cloneable]:
    pub value: T
    pub fn new(self, value: T) -> None:
        self.value = value
    pub fn has(self, other: T) -> bool:
        return self.value.equals(other)
    pub fn take(self) -> T:
        return clone(self.value)
    pub fn code(self) -> int64:
        return self.value.hash()
record Pair[T]:
    a: T
    b: T
fn both[T: Addable](p: Pair[T]) -> T:
    return p.a.add(p.b)
fn main() -> None:
    let c = Cell[complex](1i)
    print(c.has(1i))
    print(c.has(c.take()))
    print(c.value.equals(c.value))
    print(c.value.add(c.take()))
    print(c.code() == hash(1i))
    print(both(Pair[complex] { a: 1i, b: 2 }))
    let p = Pair[complex] { a: 1i, b: 2 }
    print(p.a.equals(p.b))
    print(p.a.multiply(p.b))
    print(p.equals(p))
    let d = Cell[Option[complex]](1i)
    print(d.has(None))
    print(d.has(1i))
    let e = Cell[tuple[complex, string]]((1i, `a{1}`))
    print(e.has((1i, 'a1')))
    print(e.take())
"""

GENERICS_OUTPUT = """\
true
true
true
0+2i
true
2+1i
false
0+2i
true
false
true
true
(0+1i, a1)
"""

NESTED = """record Inner:
    z: Option[complex]
record Outer:
    i: Inner
    t: tuple[complex, Union[complex, string]]
fn make() -> Outer:
    return Outer { i: Inner { z: 1i }, t: (1i, 'a') }
fn main() -> None:
    let o = make()
    print(o.equals(make()))
    print(o.i.equals(make().i))
    print(o.t.equals(make().t))
    print(o.i.z.equals(1i))
    print(o.t.equals((1i, 2i)))
    print(o.clone())
    print(o.hash() == make().hash())
    print(o == make())
    assert o.equals(make())
"""

NESTED_OUTPUT = """\
true
true
true
true
false
Outer { i: Inner { z: 0+1i }, t: (0+1i, a) }
true
true
"""

TRYING = """fn wave(n: int32) -> Result[complex, string]:
    return n > 0 ? Ok(1i) : Err('no')
fn run(n: int32) -> Result[bool, string]:
    let z = 1i
    print(z.add(try wave(1)).equals(try wave(n)))
    let t = (1i, 'a')
    return Ok(t.equals((try wave(n), 'a')))
fn tuples(n: int32) -> Result[bool, string]:
    let t = (1i, 'a')
    return Ok(t.equals((try wave(n), 'a')))
fn adds(n: int32) -> Result[complex, string]:
    let t = 1i
    return Ok(t.add(try wave(n)))
fn main() -> None:
    print(run(1))
    print(run(0))
    print(tuples(1))
    print(tuples(0))
    print(adds(1))
    print(adds(0))
"""

TRYING_OUTPUT = """\
false
Ok(true)
Err(no)
Ok(true)
Err(no)
Ok(0+2i)
Err(no)
"""

TRYLIST = """fn wave(n: int32) -> Result[list[int32], string]:
    return n > 0 ? Ok([1]) : Err('no')
fn run(n: int32) -> Result[bool, string]:
    let z = [1, 2]
    return Ok(z.equals(try wave(n)))
fn text(n: int32) -> Result[string, string]:
    return n > 0 ? Ok(`x{n}`) : Err('no')
fn cmp(n: int32) -> Result[int32, string]:
    let z = `a{n}`
    print(z.equals(try text(1)))
    return Ok(z.compare(try text(n)))
fn main() -> None:
    print(run(1))
    print(run(0))
    print(cmp(1))
    print(cmp(0))
"""

TRYLIST_OUTPUT = """\
Ok(false)
Err(no)
false
Ok(-23)
false
Err(no)
"""

REPLACED = """class Holder:
    pub static kept: tuple[complex, Option[Box]] = (1i, None)
class Box:
    pub z: complex
    pub fn new(self, z: complex) -> None:
        self.z = z
    pub fn equals(self, other: Self) -> bool:
        Holder.kept := (5i, None)
        return self.z.equals(other.z)
    pub fn hash(self) -> int64:
        return self.z.hash()
fn main() -> None:
    Holder.kept := (1i, Box(1i))
    print(Holder.kept.equals((1i, Box(1i))))
    Holder.kept := (1i, Box(1i))
    print(Holder.kept == (1i, Box(1i)))
    Holder.kept := (1i, Box(2i))
    print(Holder.kept.equals(Holder.kept))
    print(Holder.kept)
"""

REPLACED_OUTPUT = """\
true
true
true
(0+5i, None)
"""


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(METHODS, METHODS_OUTPUT, id="methods"),
        pytest.param(BOUNDS, BOUNDS_OUTPUT, id="bounds"),
        pytest.param(CONTAINERS, CONTAINERS_OUTPUT, id="records-tuples-unions"),
        pytest.param(OBJECTS, OBJECTS_OUTPUT, id="objects"),
        pytest.param(GENERICS, GENERICS_OUTPUT, id="generic-types"),
        pytest.param(NESTED, NESTED_OUTPUT, id="nested"),
        pytest.param(TRYING, TRYING_OUTPUT, id="an-argument-that-leaves"),
        pytest.param(TRYLIST, TRYLIST_OUTPUT, id="an-argument-that-leaves-beside-a-list"),
        pytest.param(REPLACED, REPLACED_OUTPUT, id="a-method-that-replaces-the-receiver"),
    ],
)
def test_provided_methods(tmp_path: Path, source: str, expected: str) -> None:
    run_with_asan(tmp_path, source, expected)


def test_an_assignment_to_a_static_field_releases_the_parts_of_a_literal(tmp_path: Path) -> None:
    source = """class Wave:
    pub static last: tuple[complex, string] = (1i, 'a')

fn main() -> None:
    Wave.last := (2i, `b{1}`)
    Wave.last := (3i, `c{1}`)
    print(Wave.last)
"""
    run_with_asan(tmp_path, source, "(0+3i, c1)\n")


def test_a_negative_zero_has_one_sign(tmp_path: Path) -> None:
    source = """fn main() -> None:
    let z = complex(1.0, -0.0)
    print(z)
    print(`{z} {(z, 1)} {complex(-0.0, 0.0)}`)
"""
    run_with_asan(tmp_path, source, "1-0i\n1-0i (1-0i, 1) -0+0i\n")


def test_a_quotient_of_large_and_small_numbers(tmp_path: Path) -> None:
    """No product inside the division overflows or vanishes when the quotient itself does not."""
    cases = [
        (3.0, 4.0, 1.0, 2.0),
        (0.0, 50.0, 30.0, 40.0),
        (1e200, 1e200, 1e200, 1e200),
        (1e-200, 1e-200, 1e-200, 0.0),
        (1e300, 0.0, 1e300, 1e-300),
        (1e150, 1e-150, 1e-150, 1e150),
        (1e-300, 2e-300, 1.0, 1.0),
        (1.5e308, 1.5e308, 1.0, 1.0),
        (1.0, 1.0, 1.5e308, 1.5e308),
        (2.0**-450, 0.0, 5e-324, 0.0),
        (2.0**500, 0.0, 2.0**-451, 0.0),
        (5e-324, 0.0, 5e-324, 5e-324),
    ]
    lines = "".join(f"    print(complex({a!r}, {b!r}) / complex({c!r}, {d!r}))\n" for a, b, c, d in cases)
    result = run_program(tmp_path, f"fn main() -> None:\n{lines}")
    assert result.returncode == 0, result.stderr
    number = r"[+-]?[\d.]+(?:e[+-]\d+)?"
    for text, parts in zip(result.stdout.splitlines(), cases, strict=True):
        a, b, c, d = map(Fraction, parts)
        size = c * c + d * d
        found = re.fullmatch(f"({number})({number})i", text)
        assert found is not None, text
        expected = float((a * c + b * d) / size), float((b * c - a * d) / size)
        # A part can be the difference of two large products, so its error is measured on the whole number.
        assert tuple(map(float, found.groups())) == pytest.approx(
            expected, rel=0, abs=1e-15 * max(map(abs, expected)) + 1e-323
        )
