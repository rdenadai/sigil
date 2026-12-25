"""Destructuring a tuple literal gives each name the value itself, not the frozen copy that a tuple keeps."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import run_program, run_with_asan

# docs/examples/02-intermediate/18b-swap-objects.sl
PROGRAMS = {
    "values-swaps-generics-match": (
        """let GA: list[int32] = [1]
let GB: list[int32] = [2]
let (gx, gy) = (GA, GB)
class K:
    pub n: int32
    pub xs: list[int32] = [0]
    pub fn new(self, n: int32):
        self.n = n
record R:
    xs: list[int32]
fn kinds() -> None:
    let l = [1]
    let s: set[int32] = {1}
    let m: map[string, int32] = {'a': 1}
    let r: array[int32, 2] = ![1, 2]
    let k = K(1)
    let o: Option[list[int32]] = l
    let n = [[1]]
    let q = (l, s, m, r, k, o, n)
    let (l2, s2, m2, r2, k2, o2, n2) = (l, s, m, r, k, o, n)
    l2.append(2)
    s2.add(2)
    m2.set('b', 2)
    k2.n := 5
    k2.xs.append(5)
    n2.get(0).append(9)
    print(l)
    print(l2)
    print([s.len(), s2.len(), m.len(), m2.len()])
    print(k.n)
    print(k.xs)
    print(o ?? [])
    print(o2 ?? [])
    print(n)
    let (c1, (c2, _), ...r3) = ([1], ([2], [3]), l, 4)
    c1.append(1)
    c2.append(2)
    print(c1)
    print(c2)
    print(r3)
    l.append(7)
    print(r3)
    let (q0, ..._) = q
    print(q0)
fn swap() -> None:
    let a = [1]
    let b = [2]
    (a, b) := (b, a)
    a.append(3)
    b.append(4)
    print(a)
    print(b)
    let k1 = K(1)
    let k2 = K(2)
    let j = k1
    (k1, (k2, _)) := (k2, (k1, k1))
    j.n := 9
    print(k1.n)
    print(k2.n)
    (gx, gy) := (gy, gx)
    gx.append(8)
    print(GA)
    print(GB)
fn rot[T](a: T, b: T, c: T) -> list[T]:
    (a, b, c) := (b, c, a)
    let (x, y) = (a, c)
    return [x, y]
fn matches(a: list[int32], b: list[int32]) -> None:
    match (a, b):
        (x, y) if x.len() > 5 => x.append(100)
        (x, y) => y.append(100)
    print(a)
    print(b)
    match (a, 1):
        (x, _) as t => print(t)
fn main() -> None:
    kinds()
    swap()
    let g = rot([1], [2], [3])
    g.get(0).append(1)
    print(g)
    matches([1], [2])
    let (x, _) = (K(1), 1)
    x.n := 2
    print(x.n)
""",
        """[1, 2]
[1, 2]
[2, 2, 2, 2]
5
[0, 5]
[1, 2]
[1, 2]
[[1, 9]]
[1, 1]
[2, 2]
([1, 2], 4)
([1, 2], 4)
[1]
[2, 3]
[1, 4]
2
9
[1]
[2, 8]
[[2, 1], [1]]
[1]
[2, 100]
([1], 1)
2
""",
    ),
    "suspension-failure-conversion-closure": (
        """effect Ask:
    fn ask() -> int32:
        ...
class K:
    pub n: int32
    pub fn new(self, n: int32):
        self.n = n
protocol Shown:
    fn show(self) -> string
class D:
    pub n: int32 = 1
    pub fn show(self) -> string:
        return `D{self.n}`
fn asker(l: list[int32], k: K) -> int32 & {Ask}:
    let (x, n, y) = (l, perform Ask.ask(), k)
    x.append(n)
    y.n := n
    let a = [n]
    let b = [n + 1]
    let c = 0
    (a, c, b) := (b, perform Ask.ask(), a)
    a.append(c)
    b.append(c)
    print(a)
    print(b)
    return match (a, perform Ask.ask()):
        (z, q) => grow(z, q)
fn grow(xs: list[int32], n: int32) -> int32:
    xs.append(n)
    print(xs)
    return n
fn effects() -> None:
    let l = [1]
    let k = K(1)
    let r = handle asker(l, k):
        effect Ask.ask():
            let (p, q) = (l, k)
            p.append(50)
            q.n := q.n + 1
            (p, q) := (l, K(0))
            p.append(51)
            return resume 7
    print(r)
    print(l)
    print(k.n)
fn fail(ok: bool) -> Result[list[int32], string]:
    if ok:
        return Ok([1])
    return Err('no')
fn tries(ok: bool) -> Result[int32, string]:
    let a = [5]
    let b = [6]
    let (x, y) = (a, try fail(ok))
    y.append(2)
    x.append(3)
    (a, b) := (b, try fail(ok))
    a.append(1)
    b.append(1)
    print(a)
    print(b)
    print(x)
    return Ok(1)
fn wide() -> None:
    let i: int32 = 3
    let w: int64 = 1
    let v: int64 = 2
    let o: Option[list[int32]] = None
    let l = [1]
    (w, v) := (i, 4)
    (o, w) := (l, w + v)
    l.append(9)
    print(o ?? [])
    print(w)
    let s: Shown = D()
    let d = D()
    let t: Shown = D()
    (s, t) := (d, s)
    d.n := 44
    print(s.show())
    print(t.show())
fn closures() -> None:
    let l = [1]
    let f = lambda x: int32 -> int32 => x + int32(l.len())
    let g = lambda x: int32 -> int32 => x * 10
    (f, g) := (g, f)
    let (h, m) = (f, l)
    m.append(1)
    print(f(2))
    print(g(2))
    print(h(3))
    let c1 = complex(1.0, 2.0)
    let c2 = complex(3.0, 4.0)
    (c1, c2) := (c2, c1)
    print(c1)
    print(c2)
    let s1 = `a{l.len()}`
    let s2 = `b{l.len()}`
    (s1, s2) := (s2, s1)
    print(`{s1}{s2}`)
fn main() -> None:
    effects()
    print(tries(true) is None)
    let _ = tries(false)
    wide()
    closures()
""",
        """[8, 7]
[7, 7]
[8, 7, 7]
7
[1, 50, 51, 7, 50, 51, 50, 51]
9
[6, 1]
[1, 1]
[5, 3]
false
[1, 9]
7
D44
D1
20
4
30
3+4i
1+2i
b2a2
""",
    ),
    "async-method-loop-junction-nesting": (
        """class K:
    pub n: int32
    pub fn new(self, n: int32):
        self.n = n
    pub fn both(self, xs: list[int32]) -> list[int32]:
        let (me, ys) = (self, xs)
        me.n := me.n + 1
        ys.append(me.n)
        return ys
async fn one(x: int32) -> list[int32]:
    return [x]
async fn work(l: list[int32], k: K) -> int32:
    let (x, y, z) = (l, await one(1), k)
    x.append(5)
    y.append(6)
    z.n := 3
    let a = [1]
    let b = [2]
    (a, b) := (await one(8), a)
    a.append(1)
    b.append(1)
    print(a)
    print(b)
    print(y)
    match (l, await one(4)):
        (p, q) => add(p, q)
    return 1
fn add(p: list[int32], q: list[int32]) -> None:
    p.append(77)
    q.append(78)
    print(q)
fn gen(l: list[int32]) -> Iterator[int32]:
    let m = [0]
    (l, m) := (m, l)
    yield int32(l.len())
    m.append(1)
    yield int32(m.len())
fn loops(l: list[int32]) -> None:
    let a = l
    let b = [100]
    for i in range(5):
        (a, b) := (b, a)
        a.append(i)
        let (t, u) = (a, [i])
        if i == 3:
            break
        t.append(-i)
        u.append(i)
    print(a)
    print(b)
fn junctions() -> None:
    let j: any[int32] = any(1, 2)
    let k: any[int32] = any(5, 6)
    let g: any[list[int32]] = any([1], [2, 3])
    (j, k) := (k, j)
    let (g2, n) = (g, 1)
    print(j == 5)
    print(g2 == [1])
    print(k == 1)
async fn main() -> None:
    let l = [0]
    let k = K(1)
    print(await work(l, k))
    print(l)
    print(k.n)
    print(k.both(l))
    print(l)
    loops(l)
    print(l)
    junctions()
    let (deep, ((a, b), ..._)) = (l, ((l, [1]), l, l))
    a.append(1000)
    b.append(1)
    print(deep)
    let (whole, _) = ((l, 1), 2)
    a.append(5)
    print(whole)
    (_, _) := (l, k)
""",
        """[8, 1]
[1, 1]
[1, 6]
[4, 78]
1
[0, 5, 77]
3
[0, 5, 77, 4]
[0, 5, 77, 4]
[0, 5, 77, 4, 1, -1, 3]
[100, 0, 0, 2, -2]
[0, 5, 77, 4, 1, -1, 3]
any(true, false)
any(true, false)
any(true, false)
[0, 5, 77, 4, 1, -1, 3, 1000]
([0, 5, 77, 4, 1, -1, 3, 1000], 1)
""",
    ),
    "module-generator-pattern-handler": (
        """effect Ask:
    fn ask() -> int32:
        ...
let MA: list[int32] = [1]
const (CA, CB) = (MA, [MA, [2]])
let (MB, ...MR) = (MA, MA, 1)
class Pair[T]:
    pub a: T
    pub b: T
    pub fn new(self, a: T, b: T):
        self.a = a
        self.b = b
    pub fn swap(self) -> None:
        let (x, y) = (self.b, self.a)
        self.a := x
        self.b := y
record P:
    xs: list[int32]
    n: int32
fn gen(l: list[int32]) -> Iterator[int32]:
    let m = [0]
    let q = l
    (q, m) := (m, q)
    yield int32(q.len())
    m.append(1)
    q.append(2)
    q.append(2)
    yield int32(m.len())
    yield int32(q.len())
fn first[T](a: T, b: T) -> T:
    return match (b, a):
        (_, x) => x
fn asker() -> int32 & {Ask}:
    return perform Ask.ask()
fn show(r: Result[Option[int32], PipelineError]) -> None:
    match r:
        Ok(v) => print(v ?? -1)
        Err(_) => print('error')
fn main() -> None:
    MB.append(5)
    print(MA)
    print(CA)
    print(CB)
    print(MR)
    let l = [1]
    let r = [2]
    let p = Pair(l, r)
    p.swap()
    p.a.append(3)
    print(r)
    let it = gen(l)
    show(next(it))
    show(next(it))
    show(next(it))
    print(l)
    first(l, r).append(8)
    print(l)
    let (Pair { a: pa, b }, P { xs, n }) = (p, P { xs: l, n: 1 })
    pa.append(4)
    print(r)
    print(xs)
    l.append(9)
    print(xs)
    let k = handle asker():
        effect Ask.ask():
            let (v, w) = (l, resume 3)
            v.append(w)
            (v, w) := (r, resume 4)
            v.append(w)
            return w
    print(k)
    print(l)
    print(r)
    let o: Option[Pair[list[int32]]] = p
    let (o2, c) = (o, true)
    match (o2, c ? l : r):
        (z, y) if c => y.append(1)
        _ => l.append(2)
    print(l)
    let words = ['a']
    let (w1, e) = (words, [1])
    w1.append('b')
    print(words)
""",
        """[1, 5]
[1, 5]
[[1, 5], [2]]
([1], 1)
[2, 3]
1
2
3
[1, 1]
[1, 1, 8]
[2, 3, 4]
[1, 1, 8]
[1, 1, 8]
4
[1, 1, 8, 9, 3]
[2, 3, 4, 4]
[1, 1, 8, 9, 3, 1]
[a, b]
""",
    ),
    "objects-that-contain-themselves": (
        """class Node:
    pub n: int32
    pub kids: list[Node] = []
    pub fn new(self, n: int32):
        self.n = n
fn main() -> None:
    let a = Node(1)
    let b = Node(2)
    (a, b) := (b, a)
    let (c, (d, _)) = (a, (b, 1))
    c.kids.append(d)
    a.n := 7
    print(c.n)
    print(a.kids.get(0).n)
    match (a, 1):
        (x, _) => x.kids.append(b)
    print(a.kids.len())
    print(pick(a, b).n)
    print(flip(a, b).n)
    let (k, ...rest) = (a, 1, 2)
    k.n := 70
    print(a.n)
    print(rest)
fn pick(a: Node, b: Node) -> Node:
    return match (b, a):
        (x, _) if x.n > 1000 => x
        (_, x) => x
fn flip[T](a: T, b: T) -> T:
    (a, b) := (b, a)
    let ((x, y), z) = ((a, b), 1)
    return x
""",
        """7
1
2
7
1
70
(1, 2)
""",
    ),
}


@pytest.mark.parametrize(("source", "expected"), PROGRAMS.values(), ids=PROGRAMS)
def test_names_take_the_values_of_a_tuple_literal(tmp_path: Path, source: str, expected: str) -> None:
    run_with_asan(tmp_path, source, expected)


HELD = """
fn pair(xs: list[int32]) -> tuple[list[int32], int32]:
    return (xs, 1)
fn main() -> None:
    let xs = [1]
    let held = (xs, 1)
    let (first, _) = held
    let (second, _) = pair(xs)
    let (_, ...rest) = (1, xs)
    match (xs, 1):
        (_, _) as whole => print(whole)
"""


def test_a_tuple_that_a_name_holds_keeps_frozen_copies(tmp_path: Path) -> None:
    source = f"{HELD}    xs.append(2)\n    print(first)\n    print(second)\n    print(rest)\n"
    run_with_asan(tmp_path, source, "([1], 1)\n[1]\n[1]\n([1],)\n")


@pytest.mark.parametrize("name", ["first", "second"])
def test_a_value_from_a_held_tuple_cannot_change(tmp_path: Path, name: str) -> None:
    result = run_program(tmp_path, f"{HELD}    {name}.append(3)\n", capture_native_output=True)
    assert result.returncode != 0
    assert "cannot change a frozen list" in result.stderr
