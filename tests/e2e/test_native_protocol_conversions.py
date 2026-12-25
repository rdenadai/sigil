"""Native conversions of protocol values to a parent, and of generic types to protocols."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import run_with_asan

# Coverage: docs/examples/03-advanced/16d-protocol-parents.sl

PROGRAMS = {
    "absent_options": (
        """
protocol A:
    fn a(self) -> int32
protocol B(A):
    fn b(self) -> int32
class C:
    pub fn a(self) -> int32:
        return 1
    pub fn b(self) -> int32:
        return 2
fn main() -> None:
    for i in range(20):
        let junk = [`some text {i}`, `other text {i} that is long enough to matter`]
        print(len(junk))
    let nb: Option[B] = None
    let cb: Option[B] = C()
    let ncc: Option[Option[B]] = cb
    let ncn: Option[Option[B]] = nb
    let nno: Option[Option[B]] = None
    let tn: Option[tuple[B, int32]] = None
    let pair: tuple[B, int32] = (C(), 1)
    let ts: Option[tuple[B, int32]] = pair
    let m: list[Option[B]] = [C(), None]
    let up: list[Option[A]] = m
    print(up)
    let mm: map[string, Option[B]] = {'a': C(), 'b': None}
    let mu: map[string, Option[A]] = mm
    print(mu)
    let ar: array[Option[B], 2] = ![nb, cb]
    let au: array[Option[A], 2] = ar
    print(au)
    let t: tuple[Option[B], ...] = (None, C())
    let tu: tuple[Option[A], ...] = t
    print(tu)
    let oo: list[Option[Option[B]]] = [ncc, ncn, nno]
    let ou: list[Option[Option[A]]] = oo
    print(ou)
    let o: Option[Option[B]] = None
    let o2: Option[Option[A]] = o
    print(o2)
    let q: Option[B] = None
    let q2: Option[A] = q
    print(q2)
    let s: set[Option[B]] = {C(), None}
    let s2: set[Option[A]] = s
    print(len(s2))
    let tt: list[Option[tuple[B, int32]]] = [tn, ts]
    let tq: list[Option[tuple[A, int32]]] = tt
    print(tq)
    let r: list[Option[Result[B, string]]] = [None, Ok(C()), Err('no')]
    let r2: list[Option[Result[A, string]]] = r
    print(r2)
""",
        """\
2
2
2
2
2
2
2
2
2
2
2
2
2
2
2
2
2
2
2
2
[C, None]
{a: C, b: None}
[None, C]
(None, C)
[C, None, None]
None
None
2
[None, (C, 1)]
[None, Ok(C), Err(no)]
""",
    ),
    "a_generic_class_that_nothing_converts": (
        """
protocol Source[T]:
    fn get(self) -> T
protocol Texts(Source[string]):
    pass
class Box[G]:
    pub value: G
    fn new(value: G):
        self.value = value
    pub fn get(self) -> string:
        return `t{1}`
fn main() -> None:
    print(Box('z').get())
""",
        """\
t1
""",
    ),
    "some_specializations_conform": (
        """
protocol Source[T]:
    fn get(self) -> T
protocol Texts(Source[string]):
    pass
protocol Plain:
    fn get(self) -> string
class Box[G]:
    pub value: G
    fn new(value: G):
        self.value = value
    pub fn get(self) -> G:
        return self.value
fn main() -> None:
    let n = Box(3)
    print(n.get())
    let s: Texts = Box(`a{1}`)
    let p: Plain = Box(`b{1}`)
    let q: Source[string] = s
    let r: Source[int32] = Box(9)
    print(s.get())
    print(p.get())
    print(q.get())
    print(r.get())
""",
        """\
3
a1
b1
a1
9
""",
    ),
    "generic_records": (
        """
protocol Has[T]:
    value: T
protocol HasText(Has[string]):
    pass
protocol Plain:
    value: string
record Pair[A]:
    value: A
fn main() -> None:
    let a = Pair[int32] { value: 1 }
    print(a.value)
    let b: HasText = Pair[string] { value: `x{1}` }
    let c: Plain = Pair[string] { value: `y{1}` }
    let d: Has[string] = b
    print(b.value)
    print(c.value)
    print(d.value)
""",
        """\
1
x1
y1
x1
""",
    ),
    "generic_functions": (
        """
protocol Source[T]:
    fn get(self) -> T
protocol Plain:
    fn get(self) -> string
class Box[G]:
    pub value: G
    fn new(value: G):
        self.value = value
    pub fn get(self) -> G:
        return self.value
    pub fn name(self) -> string:
        return 'box'
protocol Named:
    fn name(self) -> string
fn wrap[U](x: U) -> Source[U]:
    return Box[U](x)
fn named[U](x: U) -> Named:
    return Box[U](x)
fn text[T: Plain](x: T) -> string:
    return x.get()
fn main() -> None:
    print(wrap(1).get())
    print(wrap(`w{1}`).get())
    print(named(1).name())
    print(named('a').name())
    print(text(Box(`q{1}`)))
""",
        """\
1
w1
box
box
q1
""",
    ),
    "spreads_and_junctions": (
        """
protocol A:
    fn a(self) -> int32
protocol B(A):
    fn b(self) -> int32
class C:
    pub fn a(self) -> int32:
        return 1
    pub fn b(self) -> int32:
        return 2
fn show(a: A) -> int32:
    return a.a()
fn main() -> None:
    let bs: list[B] = [C(), C()]
    let xs: list[A] = [...bs, ...bs]
    print(len(xs))
    print(xs.get(1).a())
    let cs = [C()]
    let ys: list[A] = [...bs, bs.get(0)]
    print(ys.get(2).a())
    let sb: set[B] = {C()}
    let sa: set[A] = sb
    print(len(sa))
    let t: tuple[B, ...] = (C(), C())
    let ta: list[A] = [...bs]
    print(len(ta))
    let b: B = C()
    print(show(any(b, b)))
    print(show(any(C(), C())))
    print(show(all(b, b)))
""",
        """\
4
1
1
1
2
any(1, 1)
any(1, 1)
all(1, 1)
""",
    ),
    "a_value_satisfies_its_bound": (
        """
protocol N:
    fn name(self) -> string
protocol M(N):
    age: int32
protocol Src[T]:
    fn get(self) -> T
class C:
    pub age: int32 = 1
    pub fn name(self) -> string:
        return `n{self.age}`
class G:
    pub fn get(self) -> string:
        return `g{1}`
record R:
    age: int32
    s: string
fn f[T: N](x: T) -> string:
    return `{x.name()} {x}`
fn all_names[T: N](xs: list[T]) -> string:
    let out = ''
    for x in xs:
        out := `{out}{f(x)};`
    return out
fn g[T: Src[string]](x: T) -> string:
    return x.get()
fn same[T: N](x: T) -> T:
    return x
fn main() -> None:
    let n: N = C()
    let m: M = C()
    print(f(n))
    print(f(m))
    print(all_names([n, n]))
    print(all_names([m]))
    let s: Src[string] = G()
    print(g(s))
    print(same(n).name())
    print(same(m).age)
""",
        """\
n1 C
n1 C
n1 C;n1 C;
n1 C;
g1
n1
1
""",
    ),
}


@pytest.mark.parametrize("name", PROGRAMS)
def test_protocol_conversions(tmp_path: Path, name: str) -> None:
    source, expected = PROGRAMS[name]
    run_with_asan(tmp_path, source, expected)


def test_a_generic_function_converts_generic_records_and_classes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """
protocol X[T]:
    x: T

protocol S1[T]:
    fn second(self) -> T

record G[T]:
    x: T

record Two[A, B]:
    x: A
    y: B

class PC[A, B]:
    a: A
    b: B
    fn new(a: A, b: B):
        self.a = a
        self.b = b
    pub fn second(self) -> B:
        return self.b

class Box[T]:
    pub x: T
    fn new(x: T):
        self.x = x

fn read[Q](q: Q) -> Q:
    let g: G[Q] = G { x: q }
    let a: X[Q] = g
    return a.x

fn swapped[Q, R](q: Q, r: R) -> R:
    let g: Two[R, Q] = Two { x: r, y: q }
    let a: X[R] = g
    return a.x

fn nested[Q](q: Q) -> int64:
    let g: G[list[Q]] = G { x: [q, q] }
    let a: X[list[Q]] = g
    return a.x.len()

fn class_of[U](u: U) -> U:
    let s: S1[U] = PC[int32, U](1, u)
    return s.second()

fn same[U](u: U) -> U:
    let s: S1[U] = PC[U, U](u, u)
    return s.second()

fn boxed[U](u: U) -> list[U]:
    let s: X[list[U]] = Box[list[U]]([u])
    return s.x

fn main() -> None:
    let text = `t{1}`
    print(read(3))
    print(read(text))
    print(swapped(1, text))
    print(swapped(text, 2.5))
    print(nested(text))
    print(nested(1))
    print(class_of(text))
    print(class_of(7))
    print(same(text))
    print(boxed(text))
    print(boxed(3))
""",
        "3\nt1\nt1\n2.5\n2\n2\nt1\n7\nt1\n[t1]\n[3]\n",
    )


def test_error_of_std_that_the_program_does_not_name(tmp_path: Path) -> None:
    source = """
    import std.files.fs as fs
    protocol Failure:
        message: string
    fn read() -> Result[string, Failure]:
        return fs.read_text('/no/such/file')
    fn main() -> None:
        match read():
            Err(failure) => print(failure.message)
            Ok(text) => print(text)
    """
    run_with_asan(tmp_path, source, "read_text '/no/such/file': No such file or directory\n")
