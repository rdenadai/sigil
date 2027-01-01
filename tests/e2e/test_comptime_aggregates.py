"""Records, enums and collections that the compiler computes, as in docs/examples/04-expert/33-comptime.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = E2E_SKIP

# Each expression with the functions that it calls. A program prints it from both evaluations.
FUNCTIONS = """
import std.numbers.math as math
record Point:
    x: int32
    y: float64 = 2.5
    label: string = 'p'
record Box[T]:
    item: T
    more: Option[T]
type Port = int32 where 0 < value < 70000
record Server:
    host: string
    port: Port
    invariant len(host) > 1
enum Shape:
    Empty
    Circle { r: float64, at: Point }
enum Tree[T]:
    Leaf
    Node { value: T, left: Tree[T], right: Tree[T] }
fn tree(n: int32) -> Tree[int32]:
    if n == 0:
        return Tree.Leaf
    return Tree.Node { value: n, left: tree(n - 1), right: tree(n - 1) }
fn total(t: Tree[int32]) -> int32:
    return match t:
        Tree.Leaf => 0
        Tree.Node { value, left, right } => value + total(left) + total(right)
fn point(x: int32) -> Point:
    return Point { x: x, label: `p{x}` }
fn box() -> Box[int32]:
    return Box { item: 3, more: 4 }
fn server() -> Server:
    return Server { host: 'ab', port: 80 }
fn shapes() -> list[Shape]:
    return [Shape.Empty, Shape.Circle { r: 1.5, at: point(9) }]
fn counts() -> map[string, int32]:
    let m: map[string, int32] = {'a': 1}
    m.set('b', 2)
    return m
fn squares() -> map[int32, int64]:
    let m: map[int32, int64] = {1: 1}
    m.set(3, 9)
    return m
fn maybe(x: int32) -> Option[string]:
    return x == 0 ? None : `v{x}`
fn pair() -> tuple[int8, string, bool]:
    return (5, 'x', true)
fn values(count: int32) -> tuple[int32, ...]:
    return count > 1 ? (1, count) : (1,)
fn nested() -> map[int32, list[tuple[bool, Option[Point]]]]:
    return {1: [(true, None), (false, point(1))], 2: []}
fn keys() -> map[Shape, set[string]]:
    return {Shape.Empty: {'x', 'y'}, Shape.Circle { r: -0.0, at: point(0) }: {'z'}}
"""
EXPRESSIONS = (
    "point(3)",
    "box()",
    "server()",
    "shapes()",
    "counts()",
    "squares()",
    "maybe(0)",
    "maybe(5)",
    "pair()",
    "tree(3)",
    "tree(0)",
    "nested()",
    "keys()",
    "values(1)",
    "values(2)",
    "[1.5, -2.5]",
    "[true, false]",
    "{3, 1, 2}",
    "{b'a', b'b'}",
    "{'q', 'a'}",
    "{true: c'x', false: c'y'}",
    "[maybe(0), maybe(1)]",
    "[math.sin(0.5), math.exp(0.1)]",
    "![pair(), pair()]",
    "counts().values()",
    "tree(2) == tree(2)",
)


def test_a_value_is_the_same_as_at_run_time(tmp_path: Path) -> None:
    lines = "".join(f"    print({item})\n    print(comptime ({item}))\n" for item in EXPRESSIONS)
    result = run_program(tmp_path, f"{FUNCTIONS}\nfn main() -> None:\n{lines}", capture_native_output=True)
    assert result.returncode == 0, result.stderr
    printed = result.stdout.splitlines()
    assert len(printed) == 2 * len(EXPRESSIONS)
    assert printed[::2] == printed[1::2]


@pytest.mark.parametrize("optimize", [False, True])
def test_values_in_every_place_free_their_memory(tmp_path: Path, optimize: bool) -> None:
    (tmp_path / "shapes.sl").write_text("export record Point:\n    x: int32\n    y: int32\n")
    source = """
    import std.numbers.math as math
    from shapes import Point as P
    record Point:
        a: int32
    const (A, B) = comptime (2, 3)
    const (C, D) = (comptime (2, 'z'), 1)
    let arr: array[int32, A] = ![1, 2]
    type Port = int32 where 0 < value < 70000
    fn two() -> tuple[Point, P]:
        return (Point { a: 1 }, P { x: 5, y: 6 })
    fn nums(n: int32) -> list[int32]:
        let r: list[int32] = []
        for i in 0..n:
            r.append(i)
        return r
    fn nested() -> list[list[int32]]:
        return [nums(1), nums(3)]
    fn maps() -> map[int32, list[string]]:
        return {1: ['a'], 2: []}
    fn show[T](x: T) -> string:
        let table = comptime nums(3)
        table.append(7)
        return `{table} {x}`
    class Base:
        pub cache: list[int32] = comptime nums(2)
        pub fn grow(self) -> int64:
            self.cache.append(1)
            return len(self.cache)
    class Child(Base):
        pub name: string = 'c'
    fn takes(x: list[int32] = comptime nums(2)) -> int64:
        x.append(0)
        return len(x)
    async fn later() -> int32:
        let t = comptime two()
        let (a, b) = t
        return a.a + b.y
    pure fn clean(k: int32) -> int64:
        let t = comptime nested()
        t.get(0).append(k)
        return len(t.get(0))
    fn opt(k: int32) -> Option[list[int32]]:
        return k > 0 ? comptime nums(2) : None
    fn uni(k: int32) -> Union[list[int32], string]:
        if k > 0:
            return comptime nums(2)
        return 'nothing'
    fn res() -> Result[list[int32], string]:
        return Ok(comptime nums(2))
    async fn main() -> None:
        print(comptime two())
        print(show('q'))
        print(show(1))
        let c = Child()
        print(c.grow())
        print(Child().grow())
        print(takes())
        print(takes())
        print(clean(1))
        print(clean(1))
        print(comptime maps())
        for i in 0..2:
            let l = comptime nested()
            l.append([9])
            print(l)
        for n in comptime nums(2):
            print(n)
        print(opt(1))
        print(opt(0))
        print(uni(1))
        print(res())
        print((comptime nums(4)).get(3))
        print(comptime nums(4).get(3))
        print((comptime two()) == two())
        let f = lambda x: int32 -> int64 => len(comptime nums(5)) + int64(x)
        print(f(1))
        let l2: list[int64] = [1, len(comptime nums(3))]
        print(l2)
        let big: list[Port] = [Port(comptime nums(3).get(2))]
        print(big)
        let u: tuple[int32, ...] = comptime (1, 2, 3)
        print(u)
        print(A + B + D)
        print(await later())
        const again = comptime nums(3)
        print(comptime len(again))
        match comptime opt(0):
            None => print('nothing')
            found => print(found)
        comptime maps()
    """
    expected = """(Point { a: 1 }, Point { x: 5, y: 6 })
[0, 1, 2, 7] q
[0, 1, 2, 7] 1
3
3
3
3
2
2
{1: [a], 2: []}
[[0], [0, 1, 2], [9]]
[[0], [0, 1, 2], [9]]
0
1
[0, 1]
None
[0, 1]
Ok([0, 1])
3
3
true
6
[1, 3]
[2]
(1, 2, 3)
6
7
3
nothing
"""
    run_with_asan(tmp_path, source, expected, optimize=optimize)


def test_a_value_has_types_that_the_module_does_not_import(tmp_path: Path) -> None:
    (tmp_path / "shapes.sl").write_text(
        """
export record Point:
    x: int32
    y: int32
export record Holder[T]:
    items: list[T]
    first: Option[T]
export enum Mark:
    None_
    At { p: Point }
"""
    )
    (tmp_path / "maker.sl").write_text(
        """
from shapes import Point, Holder, Mark
export fn make(n: int32) -> list[Point]:
    let r: list[Point] = []
    for i in 0..n:
        r.append(Point { x: i, y: i * i })
    return r
export fn hold(n: int32) -> Holder[Point]:
    return Holder { items: make(n), first: make(1).get(0) }
export fn marks() -> map[string, Mark]:
    return {'a': Mark.None_, 'b': Mark.At { p: Point { x: 1, y: 2 } }}
export fn plus(m: list[Point]) -> int32:
    let s = 0
    for p in m:
        s += p.y
    return s
export const SAVED = comptime make(2)
"""
    )
    source = """
    import maker
    from maker import make, hold, marks, SAVED
    const POINTS = comptime make(3)
    const SUM = comptime maker.plus(POINTS)
    const SUM2 = comptime maker.plus(SAVED)
    const HELD = comptime hold(2)
    const MARKS = comptime marks()
    fn main() -> None:
        print(POINTS)
        print(SUM + SUM2)
        print(HELD)
        print(MARKS)
        print(SAVED)
        print(maker.plus(comptime make(4)))
    """
    expected = """[Point { x: 0, y: 0 }, Point { x: 1, y: 1 }, Point { x: 2, y: 4 }]
6
Holder { items: [Point { x: 0, y: 0 }, Point { x: 1, y: 1 }], first: Point { x: 0, y: 0 } }
{a: None_, b: At { p: Point { x: 1, y: 2 } }}
[Point { x: 0, y: 0 }, Point { x: 1, y: 1 }]
14
"""
    run_with_asan(tmp_path, source, expected)


def test_parts_with_a_refinement_free_their_memory(tmp_path: Path) -> None:
    source = """
    type Port = int32 where 1 <= value <= 65535
    type Even = int32 where even(value)
    type Tiny = int8 where value > 0
    type Ratio = float64 where 0.0 <= value <= 1.0
    type Name = string where len(value) > 0
    pure fn even(n: int32) -> bool:
        return n % 2 == 0
    record Box[T]:
        item: T
        more: list[T]
    record Conf:
        ports: list[Port]
        best: Option[Port]
    enum Tree[T]:
        Leaf
        Node { value: T, next: Tree[T] }
    fn ps() -> list[int32]:
        return [80, 443, 80]
    fn opt(n: int32) -> Option[int32]:
        return n > 0 ? n : None
    fn tree() -> Tree[int32]:
        return Tree.Node { value: 2, next: Tree.Node { value: 4, next: Tree.Leaf } }
    const L: list[Port] = comptime ps()
    const S: set[Port] = comptime {80, 443}
    const M: map[Name, Port] = comptime {'a': 80}
    const M2: map[int64, Port] = comptime {5: 80}
    const T: tuple[Port, string] = comptime (80, 'x')
    const V: tuple[Port, ...] = comptime (80, 81)
    const O: Option[Port] = comptime opt(3)
    const N: Option[Port] = comptime opt(0)
    const OL: Option[list[Port]] = comptime ps()
    const A: array[Port, 2] = comptime ![80, 81]
    const I: list[Tiny] = comptime [1, 5, 1]
    const R: list[Ratio] = comptime [0.5, 0.25]
    const B: Box[Port] = comptime Box { item: 1, more: [2] }
    const E: Tree[Port] = comptime tree()
    const X: list[Even] = comptime [2, 4, 2]
    const XX: list[list[Even]] = comptime [[2], [4, 6]]
    const XE: Tree[Even] = comptime tree()
    const U: Union[list[Port], string] = comptime ps()
    const C: Conf = Conf { ports: comptime ps(), best: comptime opt(2) }
    const P = comptime ps()
    fn take(ports: list[Port] = comptime ps()) -> list[Port]:
        return len(ports) == 0 ? comptime ps() : ports
    fn main() -> None:
        print(L)
        print(S)
        print(M)
        print(M2)
        print(T)
        print(V)
        print(O)
        print(N)
        print(OL)
        print(A)
        print(I)
        print(R)
        print(B)
        print(E)
        print(X)
        print(XX)
        print(XE)
        print(U)
        print(C)
        print(P)
        print(take())
        print(take(comptime [1]))
        print([L, comptime ps()])
    """
    expected = """[80, 443, 80]
{80, 443}
{a: 80}
{5: 80}
(80, x)
(80, 81)
3
None
[80, 443, 80]
[80, 81]
[1, 5, 1]
[0.5, 0.25]
Box { item: 1, more: [2] }
Node { value: 2, next: Node { value: 4, next: Leaf } }
[2, 4, 2]
[[2], [4, 6]]
Node { value: 2, next: Node { value: 4, next: Leaf } }
[80, 443, 80]
Conf { ports: [80, 443, 80], best: 2 }
[80, 443, 80]
[80, 443, 80]
[1]
[[80, 443, 80], [80, 443, 80]]
"""
    run_with_asan(tmp_path, source, expected)


def test_comptime_integer_lists_keep_storage_width_and_order(tmp_path: Path) -> None:
    source = """
    fn small() -> list[int8]:
        return [-128, -1, 0, 34, 92, 127]
    fn words() -> list[int64]:
        return [4294967296, -4294967296]
    fn flags() -> list[bool]:
        return [true, false, true]
    fn main() -> None:
        print(comptime small())
        print(comptime words())
        print(comptime flags())
    """
    run_with_asan(tmp_path, source, "[-128, -1, 0, 34, 92, 127]\n[4294967296, -4294967296]\n[true, false, true]\n")
