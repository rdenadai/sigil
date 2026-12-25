"""The values that a type creates, as in docs/examples/03-advanced/16k-default-parse-bounds.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = E2E_SKIP

PROGRAMS = {
    "scalars_and_bounds": (
        """fn main() -> None:
    print(int32.default())
    print(int32.lowest())
    print(byte.highest())
    print(int64.highest())
    print(float64.lowest())
    print(float32.highest())
    print(char.highest() == char.highest())
    print(string.default() == '')
    print(bool.default())
    print(complex.default())
    print(char.default() == char.lowest())
    print(int8.lowest())
    print(byte.default())
    print(float32.default())
""",
        ("0\n-2147483648\n255\n9223372036854775807\n-inf\ninf\ntrue\ntrue\nfalse\n0+0i\ntrue\n-128\n0\n0\n"),
    ),
    "collections_and_records": (
        """class P:
    pub x: int32 = 4
    pub static fn default() -> Self:
        return P()
@derive(Default)
record R:
    a: int32
    b: string = 'hey'
    l: list[int32]
fn main() -> None:
    let l = list[int32].default()
    l.append(3)
    print(l)
    print(set[string].default())
    print(map[string, int32].default())
    print(Option[int32].default())
    print(Option[R].default())
    let t = tuple[int32, string, R].default()
    print(t)
    print(R.default())
    print(P.default().x)
    print(array[int32, 3].default())
    print(array[string, 3].default())
    print(tuple[P, list[P]].default().len())
""",
        (
            "[3]\n"
            "{}\n"
            "{}\n"
            "None\n"
            "None\n"
            "(0, , R { a: 0, b: hey, l: [] })\n"
            "R { a: 0, b: hey, l: [] }\n"
            "4\n"
            "[0, 0, 0]\n"
            "[, , ]\n"
            "2\n"
        ),
    ),
    "parse_of_each_type": (
        """fn show(r: Result[int32, string]) -> None:
    match r:
        Ok(v) => print(v)
        Err(e) => print(e)
type Port = int32 where value > 0
type Any0 = int32 where value >= 0
type Small = Any0 where value < 10
type Name = string where len(value) > 1
fn main() -> None:
    show(int32.parse('12'))
    show(int32.parse('x1'))
    show(int32.parse(''))
    show(int32.parse('99999999999'))
    print(int8.parse('128'))
    print(byte.parse('255'))
    print(byte.parse('-1'))
    print(int64.parse('9223372036854775807'))
    print(float32.parse('0.1'))
    print(float64.parse('1e400'))
    print(bool.parse('true'))
    print(bool.parse('1'))
    print(bool.parse('True'))
    print(char.parse('ab'))
    print(char.parse('é'))
    print(string.parse('é'))
    print(Port.parse('80'))
    print(Port.parse('0'))
    print(Port.parse('q'))
    print(Small.default())
    print(Small.parse('11'))
    print(Small.parse('5'))
    print(Name.parse('a'))
    print(Name.parse('ab'))
""",
        (
            "12\n"
            "cannot parse 'x1' as int32\n"
            "cannot parse '' as int32\n"
            "cannot parse '99999999999' as int32\n"
            "Err(cannot parse '128' as int8)\n"
            "Ok(255)\n"
            "Err(cannot parse '-1' as byte)\n"
            "Ok(9223372036854775807)\n"
            "Ok(0.1)\n"
            "Err(cannot parse '1e400' as float64)\n"
            "Ok(true)\n"
            "Err(cannot parse '1' as bool)\n"
            "Err(cannot parse 'True' as bool)\n"
            "Err(cannot parse 'ab' as char)\n"
            "Ok(U+00E9)\n"
            "Ok(é)\n"
            "Ok(80)\n"
            "Err(Port requires value > 0)\n"
            "Err(cannot parse 'q' as int32)\n"
            "0\n"
            "Err(Small requires value < 10)\n"
            "Ok(5)\n"
            "Err(Name requires len(value) > 1)\n"
            "Ok(ab)\n"
        ),
    ),
    "type_parameters": (
        """fn sum[T: Addable & Default](values: list[T]) -> T:
    let total = T.default()
    for value in values:
        total += value
    return total
fn largest[T: Bounded & Comparable](values: list[T]) -> T:
    let best = T.lowest()
    for v in values:
        best := max(best, v)
    return best
fn read[T: Parsable](words: list[string]) -> Result[list[T], string]:
    let out: list[T] = []
    for w in words:
        out.append(try T.parse(w))
    return Ok(out)
fn main() -> None:
    print(sum[int32]([]))
    print(sum([1, 2]))
    print(largest([3, 9]))
    print(largest[float64]([]))
    print(read[int32](['1', '2']))
    print(read[float64](['1', 'z']))
""",
        ("0\n3\n9\n-inf\nOk([1, 2])\nErr(cannot parse 'z' as float64)\n"),
    ),
    "derived_classes": (
        """class Log:
    pub n: int32 = 7
    pub static fn default() -> Self:
        return Log()
@derive(Default, Stringable)
class Base:
    pub name: string
    pub tags: list[string]
    pub size: int32 = 3
@derive(Default, Stringable)
class Holder:
    pub base: Base
    pub maybe: Option[Holder]
    pub pair: tuple[int32, string]
    pub grid: array[list[int32], 2]
    pub bools: array[bool, 3]
    log: Log
    pub m: map[string, int32] = {'a': 1}
class Sub(Base):
    pub extra: int32 = 5
@derive(Default)
class Box[T]:
    pub value: T
    pub items: list[T]
    pub n: int32 = 2
@derive(Default)
record Pair[A, B]:
    first: A
    second: B
    third: list[A]
    fourth: string = 'z'
fn make[T: Default]() -> T:
    return T.default()
fn many[T: Default](n: int32) -> list[T]:
    let out: list[T] = []
    for i in range(n):
        out.append(T.default())
    return out
async fn later[T: Default]() -> T:
    return T.default()
async fn main() -> None:
    let h = Holder.default()
    h.grid.get(0).append(5)
    h.base.tags.append('t')
    print(h.grid)
    print(h.base)
    print(h.pair)
    print(h.bools)
    print(h.m)
    print(Holder.default().grid)
    let b = Box[int32].default()
    print((b.value, b.items, b.n))
    let c = Box[Base].default()
    c.items.append(c.value)
    print(c.items)
    print(make[Box[string]]().n)
    print(make[Pair[int32, string]]())
    print(Pair[string, list[int32]].default())
    print(many[tuple[string, Option[int32]]](2))
    print(many[array[int32, 2]](2))
    print(await later[Pair[float64, bool]]())
    print((await later[Base]()).size)
    print(comptime int32.highest())
    print(comptime make[int32]())
    let f = lambda => int32.default()
    print(f())
""",
        (
            "[[5], []]\n"
            "Base { name: , tags: [t], size: 3 }\n"
            "(0, )\n"
            "[false, false, false]\n"
            "{a: 1}\n"
            "[[], []]\n"
            "(0, [], 2)\n"
            "[Base { name: , tags: [], size: 3 }]\n"
            "2\n"
            "Pair { first: 0, second: , third: [], fourth: z }\n"
            "Pair { first: , second: [], third: [], fourth: z }\n"
            "[(, None), (, None)]\n"
            "[[0, 0], [0, 0]]\n"
            "Pair { first: 0, second: false, third: [], fourth: z }\n"
            "3\n"
            "2147483647\n"
            "0\n"
            "0\n"
        ),
    ),
    "large_fields_in_shared_cells": (
        """@derive(Default)
record Big:
    a: tuple[int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, string]
    b: string = 'b'
@derive(Default)
record Outer:
    x: Big
    y: tuple[Big, Big]
    l: list[Big]
    n: Big = Big { a: (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 's'), b: 'q' }
@derive(Default)
class K:
    pub o: Outer
    pub arr: array[Outer, 3]
fn mk[T: Default]() -> T:
    return T.default()
fn main() -> None:
    let o = Outer.default()
    print(o.x.a)
    print(o.y == (Big.default(), Big.default()))
    print(o.n.b)
    print(o == mk[Outer]())
    print(K.default().o == o)
    print(mk[K]().arr.get(2) == o)
    print(mk[tuple[Outer, Big]]() == (o, o.x))
""",
        ("(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, )\ntrue\nq\ntrue\ntrue\ntrue\ntrue\n"),
    ),
    "invariants": (
        """type NN = int32 where value >= 0
@derive(Default)
record Span:
    low: int32
    high: int32 = 5
    n: NN
    invariant low < high
@derive(Default)
record Bad:
    low: int32
    invariant low > 0
@derive(Default)
record G[T]:
    v: T
    n: int32
    invariant n >= 0
fn mk[T: Default]() -> T:
    return T.default()
fn main() -> None:
    print(Span.default())
    print(mk[Span]())
    print(G[string].default())
    print(mk[G[list[int32]]]())
""",
        ("Span { low: 0, high: 5, n: 0 }\nSpan { low: 0, high: 5, n: 0 }\nG { v: , n: 0 }\nG { v: [], n: 0 }\n"),
    ),
    "hidden_names": (
        """class Option:
    pub static fn default() -> int32:
        return 9
record Matrix:
    x: int32
protocol Default:
    static fn default() -> Self
fn mk[T: Default]() -> T:
    return T.default()
fn main() -> None:
    print(mk[int32]())
    let k = 3
    print(`{int32.default()} {list[string].default()} {int32.parse('4')}`)
    print(['1', 'x'] |> transform(lambda s: string -> Result[int32, string] => int32.parse(s)) |> to_list())
    print(int32.lowest().to_string().len())
    let xs = list[int32].default().len()
    print(xs)
    if int32.default() == 0:
        print('zero')
    for x in list[int32].default():
        print(x)
    let m = match int32.parse('77'):
        Ok(v) => v
        Err(_) => int32.default()
    print(m)
    print(-int32.highest())
    print(int32.highest() - 1)
    print(float64.parse('nan').to_string())
    print(float64.parse('inf'))
    print(string.parse('a').to_string())
""",
        (
            "0\n"
            "0 [] Ok(4)\n"
            "Ok([Ok(1), Err(cannot parse 'x' as int32)])\n"
            "11\n"
            "0\n"
            "zero\n"
            "77\n"
            "-2147483647\n"
            "2147483646\n"
            "Ok(nan)\n"
            "Ok(inf)\n"
            "Ok(a)\n"
        ),
    ),
    "complex_and_own_protocols": (
        """@derive(Default)
record R:
    c: complex
    t: tuple[complex, string]
    o: Option[complex]
@derive(Default)
class K:
    pub c: complex
    pub r: R
    pub d: complex = 2i
protocol Reader:
    static fn parse(text: string) -> Result[Self, string]
    fn compare(self, other: Self) -> int32
protocol Zero(Default):
    fn add(self, other: Self) -> Self
class Celsius:
    pub v: float64
    fn new(v: float64):
        self.v = v
    pub static fn parse(text: string) -> Result[Self, string]:
        return Ok(Celsius(try float64.parse(text)))
    pub fn compare(self, other: Self) -> int32:
        return self.v.compare(other.v)
fn mk[T: Default]() -> T:
    return T.default()
fn top[T: Reader](a: string, b: string) -> Result[T, string]:
    let x = try T.parse(a)
    let y = try T.parse(b)
    return x.compare(y) > 0 ? Ok(x) : Ok(y)
fn z[T: Zero](a: T) -> T:
    return a.add(T.default())
fn main() -> None:
    print(complex.default())
    print(R.default())
    let k = K.default()
    print(k.c)
    print(k.d)
    print(k.r)
    print(mk[complex]())
    print(mk[tuple[complex, complex]]())
    let c = complex.default() + 1i
    print(c)
    print(top[int32]('3', '20'))
    match top[Celsius]('3.5', '2'):
        Ok(v) => print(v.v)
        Err(e) => print(e)
    match top[Celsius]('3.5', 'k'):
        Ok(v) => print(v.v)
        Err(e) => print(e)
    print(z(4))
    print(z(2i))
    for i in 0..3:
        let s = string.parse(`a{i}`)
        let q = int32.parse(`b{i}`)
        let l = list[string].default()
        l.append('x')
    print(byte.parse('256'))
    print(int8.parse('-128'))
    print(int8.parse('-129'))
    print(int32.parse(' 4'))
    print(int32.parse('4\\n'))
    print(int32.parse('a\\0b'))
    print(char.parse(''))
    print(int32.parse('é\\''))
""",
        (
            "0+0i\n"
            "R { c: 0+0i, t: (0+0i, ), o: None }\n"
            "0+0i\n"
            "0+2i\n"
            "R { c: 0+0i, t: (0+0i, ), o: None }\n"
            "0+0i\n"
            "(0+0i, 0+0i)\n"
            "0+1i\n"
            "Ok(20)\n"
            "3.5\n"
            "cannot parse 'k' as float64\n"
            "4\n"
            "0+2i\n"
            "Err(cannot parse '256' as byte)\n"
            "Ok(-128)\n"
            "Err(cannot parse '-129' as int8)\n"
            "Ok(4)\n"
            "Ok(4)\n"
            "Err(cannot parse string containing NUL as int32)\n"
            "Err(cannot parse '' as char)\n"
            "Err(cannot parse 'é'' as int32)\n"
        ),
    ),
    "order_of_declared_defaults": (
        """fn log(n: int32) -> int32:
    print(n)
    return n
class A:
    pub static fn default() -> Self:
        print('A')
        return A()
@derive(Default)
class B:
    pub a: int32 = log(1)
    pub b: A
    pub c: int32 = log(3)
fn main() -> None:
    let b = B.default()
""",
        ("1\nA\n3\n"),
    ),
    "arrays_of_objects": (
        """fn main() -> None:
    let a = array[int32, 100000].default()
    print(a.len())
    print(a.get(99999))
    let b = array[list[string], 1000].default()
    b.get(3).append('x')
    print(b.get(4))
    let c = array[array[int32, 0], 2].default()
    print(c)
""",
        ("100000\n0\n[]\n[[], []]\n"),
    ),
    "an_effect_before_the_method": (
        """effect Ask:
    fn q() -> string:
        ...
fn run() -> Result[int32, string] & {Ask}:
    let a = int32.parse(perform Ask.q())
    let b = try int32.parse(perform Ask.q())
    let c = int32.default() + b
    return Ok(c)
fn gen[T: Parsable & Default]() -> T & {Ask}:
    return match T.parse(perform Ask.q()):
        Ok(v) => v
        Err(e) => T.default()
fn main() -> None:
    let r = handle run():
        effect Ask.q() => resume '4'
    print(r)
    let g = handle gen[int64]():
        effect Ask.q() => resume 'x'
    print(g)
""",
        ("Ok(4)\n0\n"),
    ),
}

GEO = """module geo
export type Port = int32 where value > 0
export type NN = int32 where value >= 0
@derive(Default)
export record Point:
    x: int32
    y: int32 = 2
    invariant y > 0
@derive(Default)
export record Pair[A, B]:
    a: A
    b: B
    n: int32
    invariant n == 0
@derive(Default)
export class Box[T]:
    pub v: T
    pub p: Point
    pub l: list[T] = []
export fn make[T: Default]() -> T:
    return T.default()
export fn read[T: Parsable](text: string) -> Result[T, string]:
    return T.parse(text)
"""

MODULE_USER = """import geo
from geo import Point, Box
@derive(Default)
class Mine:
    pub box: geo.Box[Point]
    pub nn: geo.NN
class Own:
    pub n: int32 = 8
    pub static fn default() -> Self:
        return Own()
fn main() -> None:
    print(geo.Port.parse('0'))
    print(geo.Port.parse('8'))
    print(geo.NN.default())
    print(geo.Point.default())
    print(Point.default())
    print(geo.Pair[int32, string].default())
    print(geo.Box[int32].default().v)
    print(Box[string].default().p)
    print(Mine.default().box.v)
    print(geo.make[Own]().n)
    print(geo.make[geo.Pair[Point, bool]]())
    print(geo.read[bool]('false'))
    print(list[geo.Point].default().len())
    print(Option[Point].default())
"""

MODULE_OUTPUT = """Err(Port requires value > 0)
Ok(8)
0
Point { x: 0, y: 2 }
Point { x: 0, y: 2 }
Pair { a: 0, b: , n: 0 }
0
Point { x: 0, y: 2 }
Point { x: 0, y: 2 }
8
Pair { a: Point { x: 0, y: 2 }, b: false, n: 0 }
Ok(false)
0
None
"""


@pytest.mark.parametrize("name", PROGRAMS)
def test_programs(tmp_path: Path, name: str) -> None:
    run_with_asan(tmp_path, *PROGRAMS[name])


def test_a_default_that_breaks_an_invariant_stops_the_program(tmp_path: Path) -> None:
    source = "@derive(Default)\nrecord Bad:\n    low: int32\n    invariant low > 0\n"
    result = run_program(
        tmp_path, source + "fn main() -> None:\n    print(Bad.default())\n", capture_native_output=True
    )
    assert (tmp_path / "build/program").is_file(), result.stderr
    assert result.returncode != 0
    assert "contract violated: invariant low > 0" in result.stderr


def test_types_of_another_module(tmp_path: Path) -> None:
    (tmp_path / "geo.sl").write_text(GEO)
    run_with_asan(tmp_path, MODULE_USER, MODULE_OUTPUT)


def test_generic_code_calls_a_generic_static_method_of_an_imported_class(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/12-modules-and-imports.sl
    (tmp_path / "boxes.sl").write_text(
        """export class Box[T]:
    pub items: list[T]

    fn new(items: list[T]):
        self.items = items

    pub static fn made[K](item: T, by: Callable[T, K]) -> Box[K]:
        return Box[K]([by(item)])
"""
    )
    run_with_asan(
        tmp_path,
        """import boxes
from boxes import Box

fn named[T](item: T) -> list[T]:
    return Box[T].made(item, lambda same => same).items

fn by_module[T, K](item: T, by: Callable[T, K]) -> list[K]:
    return boxes.Box[T].made(item, by=by).items

fn main() -> None:
    print(named(3))
    print(named(`a{1}`))
    print(by_module(4, lambda n => `b{n}`))
""",
        "[3]\n[a1]\n[b4]\n",
    )
