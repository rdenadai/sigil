"""A junction converts as one value to an optional, wherever a value is stored."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_a_junction_result_is_stored_as_an_option(tmp_path: Path) -> None:
    # docs/examples/03-advanced/18-junctions.sl
    run_with_asan(
        tmp_path,
        """class T:
    pub k: int32 = 4
    fn n(self) -> int32:
        return 1
    fn s(self) -> string:
        return `s {1}`
    fn put(self, o: Option[any[string]], b: int32) -> int32:
        if o is None:
            return 0
        return b
class H:
    pub o: Option[any[int32]]
    pub text: Option[any[string]]
    fn new(text: Option[any[string]]):
        self.text = text
fn give() -> Option[any[string]]:
    let y = any(T(), T())
    return y.s()
fn takes(o: Option[any[string]]) -> bool:
    return o is None
fn each(o: Option[string]) -> string:
    return o ?? 'none'
fn defaulted(n: int32, o: Option[any[string]] = None) -> string:
    if o is None:
        return `{n} none`
    return `{n} some`
fn inc(x: int32) -> int32:
    return x + 1
fn generic[X](o: Option[any[X]]) -> bool:
    return o is None
fn bools(o: Option[bool]) -> int32:
    return 7
fn wrap(ok: bool) -> Result[any[string], any[string]]:
    let y = any(T(), T())
    if ok:
        return Ok(y.s())
    return Err(y.s())
async fn later() -> Option[any[string]]:
    let y = any(T(), T())
    return y.s()
fn main() -> None:
    let y = any(T(), T())
    let x: Option[any[int32]] = y.n()
    print(x ?? any(9))
    let x2: Option[any[string]] = y.s()
    print(x2 ?? any('z'))
    x2 := y.s()
    print(x2 ?? any('z'))
    let x3: Option[any[int32]] = y.k
    print(x3 ?? any(9))
    let x4: Option[any[int32]] = y.n() + 1
    print(x4 ?? any(9))
    let x5: Option[any[int32]] = inc(y.n())
    print(x5 ?? any(9))
    print(give() ?? any('z'))
    print(takes(y.s()))
    print(takes(o=any('a', 'b')))
    print(takes(None))
    print(each(y.s()))
    print(defaulted(1, y.s()))
    print(defaulted(any(1, 2), y.s()))
    print(generic[string](y.s()))
    let h = H(y.s())
    print(h.text ?? any('z'))
    h.o := y.n()
    print(h.o ?? any(9))
    h.text := y.s()
    print(h.text ?? any('z'))
    print(T().put(y.s(), 3))
    print(y.put(y.s(), 3))
    let l: list[Option[any[string]]] = [y.s(), None]
    l.append(y.s())
    print(l.len())
    let m: map[string, Option[any[string]]] = {'a': y.s()}
    print(m.len())
    let neg: Option[any[int32]] = -y.n()
    print(neg ?? any(9))
    let wide: Option[any[int64]] = y.n()
    print(wide is None)
    let deep: Option[Option[any[string]]] = y.s()
    print(deep is None)
    let temporary: Option[any[string]] = any(T(), T()).s()
    print(temporary ?? any('z'))
    let f = takes
    print(f(y.s()))
    match wrap(true):
        Ok(v) => print(v)
        Err(v) => print('err')
    match wrap(false):
        Ok(v) => print('ok')
        Err(v) => print(v)
    let b = true
    let t: Option[any[string]] = b ? y.s() : any('n')
    print(t ?? any('z'))
""",
        "any(1, 1)\nany('s 1', 's 1')\nany('s 1', 's 1')\nany(4, 4)\nany(2, 2)\nany(2, 2)\n"
        "any('s 1', 's 1')\nfalse\nfalse\ntrue\nany('s 1', 's 1')\n1 some\n"
        "any('1 some', '2 some')\nfalse\nany('s 1', 's 1')\nany(1, 1)\nany('s 1', 's 1')\n3\n"
        "any(3, 3)\n3\n1\nany(-1, -1)\nfalse\nfalse\nany('s 1', 's 1')\nfalse\n"
        "any('s 1', 's 1')\nany('s 1', 's 1')\nany('s 1', 's 1')\n",
    )


def test_a_junction_result_is_stored_as_an_option_in_effectful_code(tmp_path: Path) -> None:
    # docs/examples/03-advanced/18-junctions.sl
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> string:
        ...
class T:
    fn s(self) -> string:
        return `s {1}`
fn takes(o: Option[any[string]]) -> bool:
    return o is None
fn work() -> string & {Ask}:
    let y = any(T(), T())
    let o: Option[any[string]] = y.s()
    let a = perform Ask.ask()
    o := y.s()
    let b = perform Ask.ask()
    return `{o is None} {takes(y.s())} {a}{b}`
fn opt() -> Option[any[string]] & {Ask}:
    let y = any(T(), T())
    let a = perform Ask.ask()
    return y.s()
fn main() -> None:
    let r = handle work():
        effect Ask.ask() => resume `r {1}`
    print(r)
    let q: Option[any[string]] = handle opt():
        effect Ask.ask() => resume `r {1}`
    print(q ?? any('z'))
""",
        "false false r 1r 1\nany('s 1', 's 1')\n",
    )


def test_the_members_of_a_junction_widen_wherever_it_is_stored(tmp_path: Path) -> None:
    # docs/examples/03-advanced/18-junctions.sl
    run_with_asan(
        tmp_path,
        """class T:
    pub v: float32 = 1.5
    fn n(self) -> int32:
        return 1
    fn m(self) -> any[int32]:
        return any(1, 2)
fn give(y: any[T]) -> Option[any[int64]]:
    return y.n()
fn show(o: Option[any[int64]]) -> None:
    let v = o ?? any(int64(9))
    print(v + int64(5))
class H:
    pub o: Option[any[int64]]
fn res(y: any[T]) -> Result[any[int64], string]:
    return Ok(y.n())
fn main() -> None:
    let y: any[T] = any(T(), T())
    let w: Option[any[int64]] = y.n()
    let v = w ?? any(int64(9))
    print(v)
    print(v + int64(5))
    let b: Option[any[float64]] = y.v
    print(b ?? any(0.5))
    show(give(y))
    show(y.n())
    w := y.n()
    show(w)
    let k = any(1, 2)
    let q: Option[any[int64]] = k
    show(q)
    let z: Option[any[int64]] = any(3, 4)
    show(z)
    let ls: list[any[int64]] = [y.n()]
    for e in ls:
        print(e + int64(5))
    let lo: list[Option[any[int64]]] = [y.n(), any(1), None]
    for e in lo:
        show(e)
    let r = res(y)
    match r:
        Ok(v) => print(v + int64(5))
        Err(e) => print(e)
    let t: tuple[Option[any[int64]], any[int64]] = (y.n(), y.n())
    let (t1, t2) = t
    show(t1)
    print(t2 + int64(5))
    let h = H()
    h.o := y.n()
    show(h.o)
    let deep: Option[Option[any[int64]]] = y.n()
    show(deep ?? None)
""",
        "any(1, 1)\nany(6, 6)\nany(1.5, 1.5)\nany(6, 6)\nany(6, 6)\nany(6, 6)\nany(6, 7)\nany(8, 9)\n"
        "any(6, 6)\nany(6, 6)\nany(6)\nany(14)\nany(6, 6)\nany(6, 6)\nany(6, 6)\nany(6, 6)\nany(6, 6)\n",
    )


def test_optional_junctions_of_protocols_generics_and_tasks(tmp_path: Path) -> None:
    # docs/examples/03-advanced/18-junctions.sl
    run_with_asan(
        tmp_path,
        """protocol Named:
    fn name(self) -> string:
        ...
class T:
    pub v: float32 = 1.5
    fn name(self) -> string:
        return `n {1}`
    fn me(self) -> T:
        return self
    fn cx(self) -> complex:
        return 2i
class Box[X]:
    pub item: Option[any[X]]
    fn put(self, x: any[X]) -> None:
        self.item := x
fn gen[X](x: X) -> Option[any[X]]:
    return any(x, x)
fn proto(o: Option[any[Named]]) -> bool:
    return o is None
async fn go() -> Option[any[string]]:
    return any(T(), T()).name()
async fn main() -> None:
    let y = any(T(), T())
    let a: Option[any[Named]] = y.me()
    print(a is None)
    print(proto(y.me()))
    let b: Option[any[float64]] = y.v
    print(b is None)
    let c: Option[any[complex]] = y.cx()
    print(c is None)
    print(gen('g') ?? any('z'))
    let box = Box[string]()
    box.put(y.name())
    print(box.item ?? any('z'))
    let g = await go()
    print(g ?? any('z'))
    let e: Option[all[string]] = all(T()).name()
    print(e ?? all('z'))
    let em: Option[any[int32]] = any()
    print(em is None)
""",
        "false\nfalse\nfalse\nfalse\nany('g', 'g')\nany('n 1', 'n 1')\nany('n 1', 'n 1')\nall('n 1')\nfalse\n",
    )


def test_a_type_test_reads_the_junction_of_an_option(tmp_path: Path) -> None:
    # docs/examples/03-advanced/18-junctions.sl
    run_with_asan(
        tmp_path,
        """class A:
    pub s: string
    pub fn new(s: string):
        self.s = s
fn f(j: Option[any[int32]]) -> string:
    if j is any[int32]:
        if j == 2:
            return 'two'
        return 'other'
    return 'none'
fn g(j: Option[all[string]]) -> string:
    return match j:
        None => 'n'
        k: all[string] if k == `{'a'}` => `all a {k}`
        k: all[string] => `{k}`
fn h(j: Option[any[A]]) -> string:
    return match j:
        k: any[A] => k.s == 'q' ? 'q' : 'no q'
        _ => 'none'
fn main() -> None:
    print((f(None), f(any(1, 2)), f(any(3))))
    print((g(None), g(all('a', 'a')), g(all('a', 'b'))))
    print((h(None), h(any(A('p'), A(`{'q'}`))), h(any(A('p')))))
    let o: Option[any[int32]] = any(4, 5)
    if o is not None:
        print('not none')
""",
        "(none, two, other)\n(n, all a all('a', 'a'), all('a', 'b'))\n(none, q, no q)\nnot none\n",
    )
