"""A class without `new` runs each constructor of its bases once."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_the_constructors_of_every_base_run_once(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/15-constructors-and-c3.sl
    run_with_asan(
        tmp_path,
        """class A:
    pub x: int32 = 1
    fn new():
        print('A')
        self.x := 5
class D(A):
    pub y: int32 = 2
class E(D):
    pub z: Option[string]
class P:
    pub name: string
    fn new(name: string, times: int32 = 2):
        self.name = `{name} {times}`
        print(`P {name}`)
class Q(P):
    pub q: int32 = 3
class R(Q):
    pub r: int32 = 4
    fn new(k: string):
        super(k)
        self.r := 9
class Mix:
    pub m: list[string]
    fn new(m: list[string]):
        self.m = m
        print('Mix')
class Both(Q, Mix):
    pub b: int32 = 1
class Root:
    pub root: string
    fn new(root: string):
        self.root = `root {root}`
        print('Root')
class Left(Root):
    pub l: int32 = 1
class Right(Root):
    pub r: int32 = 2
class Diamond(Left, Right):
    pub d: int32 = 3
abstract class Abs(P):
    fn go(self) -> string:
        ...

class Con(Abs):
    override fn go(self) -> string:
        return self.name
class Box[T]:
    pub item: T
    fn new(item: T):
        self.item = item
class IntBox(Box[int32]):
    pub i: int32 = 0
class Gen[U](Box[list[U]]):
    pub g: int32 = 0
class Same[T](Box[T]):
    pub s: int32 = 0
class First:
    pub a: int32 = 0
    fn new(k: int32 = 1):
        self.a := k
class Second:
    pub b: int32 = 0
    fn new(k: int32 = 2):
        self.b := k
class Defaults(First, Second):
    pub c: int32 = 1
class Initial(P):
    pub name: string = 'own'
fn main() -> None:
    print(D().x)
    print(E().x)
    print(Q('q').name)
    print(R('r').name)
    let b = Both(name='both', m=['i'])
    print(`{b.name} {len(b.m)} {b.b}`)
    let d = Diamond(`dia {1}`)
    print(`{d.root} {d.l} {d.r} {d.d}`)
    print(Con('con').go())
    print(IntBox(4).item)
    print(Gen[string](['a', 'b']).item)
    print(Same('t').item)
    print(Same[string]('t2').item)
    let four = Defaults()
    print(`{four.a} {four.b}`)
    print(Initial('given').name)
""",
        "A\n5\nA\n5\nP q\nq 2\nP r\nr 2\nP both\nMix\n"
        "both 2 1 1\nRoot\nroot dia 1 1 2 3\nP con\ncon 2\n4\n[a, b]\nt\nt2\n1 2\n"
        "P given\ngiven 2\n",
    )


def test_effects_of_base_constructors_reach_the_call(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> string:
        ...
class A:
    pub n: string = ''
    fn new() & {Ask}:
        self.n := perform Ask.ask()
class B(A):
    pub b: int32 = 1
class C(B):
    pub c: int32 = 1
class P:
    pub n: string
    fn new(n: string):
        self.n = n
class Q(P):
    pub items: list[string] = [`q {1}`]
class R(Q):
    pub r: string
    fn new(r: string, n: string):
        super(n)
        self.r = r
fn good() -> string & {Ask}:
    let b = B()
    let c = C()
    let q = Q(perform Ask.ask())
    return `{b.n} {c.n} {q.n} {b.b}`
async fn mk(s: string) -> string:
    let q = Q(s)
    return q.n
async fn main() -> None:
    let r = handle good():
        effect Ask.ask() => resume `asked {1}`
    print(r)
    let z = R(`r {1}`, `n {2}`)
    print(`{z.r} {z.n} {len(z.items)}`)
    print(await mk(`m {1}`))
    let f: Callable[string, string] = lambda s: string -> string => Q(s).n
    print(f(`l {1}`))
    let o: Option[P] = Q('opt')
    print(o?.n ?? 'none')
""",
        "asked 1 asked 1 asked 1 1\nr 1 n 2 1\nm 1\nl 1\nopt\n",
    )


def test_the_constructors_of_imported_bases_run(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/12-modules.sl
    (tmp_path / "lib.sl").write_text(
        """export Ask
class Secret:
    pub v: int32 = 7
fn hidden() -> string:
    return `hidden {1}`
effect Ask:
    fn ask() -> int32:
        ...
export class Base:
    pub text: string
    fn new(text: string, extra: string = hidden()):
        self.text = `{text} {extra}`
export class Own:
    pub n: int32 = 0
    fn new():
        self.n := 42
export class Middle(Own):
    pub m: int32 = 1
export class Asks:
    pub n: int32 = 0
    fn new() & {Ask}:
        self.n := perform Ask.ask()
export class Reads:
    pub line: string = ''
    fn new():
        self.line := input()
export class Box[T]:
    pub item: T
    fn new(item: T):
        self.item = item
export class MidBox[T](Box[T]):
    pub q: int32 = 1
export class Mid2(Own):
    pub m: int32 = 1
    fn new():
        super()
"""
    )
    result = run_program(
        tmp_path,
        """import lib
from lib import Base, Own, Middle, Reads, Box, MidBox, Asks, Ask
class A(Base):
    pub a: int32 = 1
class B(Own):
    pub b: int32 = 1
class C(Middle):
    pub c: int32 = 1
class D(Middle, Base):
    pub d: int32 = 1
class F(MidBox[string]):
    pub f: int32 = 1
class G[T](MidBox[list[T]]):
    pub g: int32 = 1
class H(Reads):
    pub h: int32 = 1
class K(Asks):
    pub k: int32 = 1
fn build() -> int32 & {Ask}:
    let k = K()
    return k.n + k.k
fn main() -> None:
    print(A('a').text)
    print(B().n)
    print(C().n)
    let d = D('d')
    print(`{d.n} {d.text}`)
    print(F('f').item)
    print(G[int32]([1]).item)
    print(lib.Middle().n)
    print(lib.MidBox[int32](3).item)
    print(H().line)
    let r = handle build():
        effect Ask.ask() => resume 5
    print(r)
""",
        capture_native_output=True,
        input_data="typed\n",
    )
    assert (result.stdout, result.stderr) == (
        "a hidden 1\n42\n42\n42 d hidden 1\nf\n[1]\n42\n3\ntyped\n6\n",
        "",
    )


PARTS = """export class Engine:
    pub power: int32
    pub label: string = `engine {1}`
    fn new(power: int32, boost: int32 = 5):
        self.power = power + boost
    pub fn run(self) -> string:
        return `{self.label} {self.power}`
export class Plain:
    pub plain: string = `plain {1}`
    pub fn tell(self) -> string:
        return self.plain
export class Body[T]:
    pub load: T
    pub tags: list[string]
    fn new(load: T, tags: list[string]):
        self.load = load
        self.tags = tags
    pub fn size(self) -> int64:
        return self.tags.len()
export class Both(Plain, Engine):
    pub both: string = `both {1}`
"""
CLASSES = """import parts
from parts import Engine, Plain, Body, Both
effect Ask:
    fn ask() -> string:
        ...
protocol Runs:
    fn run(self) -> string:
        ...
class Logged:
    pub log: list[string] = []
    fn new():
        self.log.append(`made {1}`)
class Asked:
    pub asked: string = ''
    fn new() & {Ask}:
        self.asked := perform Ask.ask()
class Car(Engine, Body[string], Logged):
    pub own: string = `own {1}`
class Tuned(Car):
    pub extra: int32 = 7
class Deep(Tuned, Plain):
    override fn run(self) -> string:
        return `deep {super.run()}`
class Named(Both):
    pub name: string
    fn new(name: string, power: int32):
        super(power)
        self.name = name
class Second(Plain, Logged):
    pub s: int32 = 1
class Pair[T](Body[T], Engine):
    pub pair: int32 = 2
class Quiet(Asked, Engine):
    pub q: int32 = 3
class Whole(parts.Engine, Plain):
    pub w: int32 = 4
fn show(r: Runs) -> string:
    return r.run()
fn engine(e: Engine) -> int32:
    return e.power
fn body(b: Body[string]) -> string:
    return b.load
fn logged(l: Logged) -> int64:
    return l.log.len()
fn ask() -> string & {Ask}:
    let q = Quiet(1)
    return `{q.asked} {q.power} {q.q}`
fn main() -> None:
    let car = Car(10, `load {1}`, ['a', 'b'])
    print(`{car.run()} {car.load} {car.size()} {car.own} {logged(car)} {engine(car)} {body(car)}`)
    let tuned = Tuned(power=20, tags=['c'], load='x')
    print(`{show(tuned)} {tuned.extra} {logged(tuned)} {body(tuned)}`)
    let deep = Deep(30, 'y', [])
    print(`{show(deep)} {deep.tell()} {deep.size()}`)
    let named = Named(`n {1}`, 40)
    print(`{named.name} {named.run()} {named.both} {named.tell()}`)
    let second = Second()
    print(`{second.tell()} {logged(second)}`)
    let pair = Pair[int32](5, ['p'], 6)
    print(`{pair.load} {pair.power} {pair.size()} {pair.run()}`)
    let whole = Whole(8)
    print(`{whole.run()} {whole.tell()}`)
    let r = handle ask():
        effect Ask.ask() => resume `asked {1}`
    print(r)
    let items: list[Engine] = [car, tuned, deep, named, whole]
    let total = 0
    for item in items:
        total += item.power
    print(total)
"""
SEVERAL_BASES = (
    "engine 1 15 load 1 2 own 1 1 15 load 1\nengine 1 25 7 1 x\ndeep engine 1 35 plain 1 0\n"
    "n 1 engine 1 45 both 1 plain 1\nplain 1 1\n5 11 1 engine 1 11\nengine 1 13 plain 1\nasked 1 6 3\n133\n"
)


def test_the_constructors_of_several_bases_run(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/15-constructors-and-c3.sl
    imports = "import parts\nfrom parts import Engine, Plain, Body, Both\n"
    assert CLASSES.startswith(imports)
    source = PARTS.replace("export ", "") + CLASSES.removeprefix(imports).replace("parts.Engine", "Engine")
    run_with_asan(tmp_path, source, SEVERAL_BASES)


def test_the_constructors_of_several_imported_bases_run(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/12-modules.sl
    (tmp_path / "parts.sl").write_text(PARTS)
    result = run_program(tmp_path, CLASSES, capture_native_output=True)
    assert (result.stdout, result.stderr) == (SEVERAL_BASES, "")


def test_a_class_that_cannot_be_made_compiles_when_nothing_makes_it(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/15-constructors-and-c3.sl
    source = """class Base:
    pub name: string
class Sub(Base):
    pub extra: int32 = 5
fn main() -> None:
    print(1)
"""
    assert run_program(tmp_path, source, capture_native_output=True).stdout == "1\n"
