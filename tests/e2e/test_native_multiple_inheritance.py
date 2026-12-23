"""Objects with several bases, as in docs/examples/02-intermediate/15-constructors-and-c3.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_every_base_finds_its_fields_and_methods(tmp_path):
    # docs/examples/02-intermediate/15-constructors-and-c3.sl: an object is used as each of its bases.
    run_with_asan(
        tmp_path,
        """class A:
    pub a: int32
    fn new(a: int32):
        self.a = a
    fn geta(self) -> int32:
        return self.a
    fn over(self) -> string:
        return 'A'
class C:
    pub c: string
    fn new(c: string):
        self.c = c
    fn getc(self) -> string:
        return self.c
    fn setc(self, c: string) -> None:
        self.c := c
class E:
    pub e: list[string]
    fn new(e: list[string]):
        self.e = e
    fn gete(self) -> list[string]:
        return self.e
class D(A, C, E):
    pub d: string
    fn new(a: int32, c: string, e: list[string], d: string):
        super(a=a, c=c, e=e)
        self.d = d
    override fn over(self) -> string:
        return `D{super.over()}{self.c}`
fn pa(a: A) -> A:
    a.a := a.a + 1
    return a
fn pc(c: C) -> C:
    c.setc(`{c.c}!`)
    c.c := `{c.c}?`
    return c
fn pe(e: E) -> list[string]:
    e.e.append('z')
    e.e := [...e.e, 'y']
    return e.gete()
fn main() -> None:
    let d = D(1, `x{1}`, [`e{1}`], `d{1}`)
    print(pa(d).a)
    print(pa(d).geta())
    print(pa(d).over())
    print(pc(d).c)
    print(pc(d).getc())
    print(pe(d))
    print(d.a)
    print(d.c)
    print(d.d)
    let l: list[A] = [d, A(9)]
    for x in l:
        print(x.a)
        print(x.over())
    let o: Option[C] = d
    print((o ?? C('n')).c)
""",
        "2\n3\nDAx1\nx1!?\nx1!?!?\n[e1, z, y]\n4\nx1!?!?\nd1\n4\nDAx1!?!?\n9\nA\nx1!?!?\n",
    )


def test_displaced_fields_in_every_construct(tmp_path):
    # docs/examples/02-intermediate/15-constructors-and-c3.sl: protocols, unions, patterns, collections, and equality.
    run_with_asan(
        tmp_path,
        """protocol HasC:
    c: string
    fn getc(self) -> string:
        ...
class Pre:
    pub p: float64 = 1.5
class A(Pre):
    pub a: int32 = 5
class C:
    pub c: string = `c{1}`
    pub n: Option[string] = `n{1}`
    fn getc(self) -> string:
        return self.c
    fn to_string(self) -> string:
        return `<{self.c}>`
class Z:
    pub z: list[int32] = [1]
class D(C, A, Z):
    pub d: string = `d{1}`
class Holder:
    pub c: C
    fn new(c: C):
        self.c = c
fn show(h: HasC) -> string:
    h.c := `{h.c}+`
    return `{h.c}{h.getc()}`
fn pick(u: Union[C, int32]) -> string:
    return match u:
        x: C => x.c
        n: int32 => 'int'
fn main() -> None:
    let d = D()
    let c: C = d
    let a: A = d
    let z: Z = d
    print(show(c))
    print(show(d))
    print(`{c} {d}`)
    print(a.a)
    print(a.p)
    let pre: Pre = a
    pre.p := 2.5
    print(d.p)
    z.z.append(2)
    print(d.z)
    print(pick(c))
    let h = Holder(d)
    let held = h.c
    held.c := 'hold'
    print(d.c)
    h.c := C()
    print(h.c.c)
    let t: tuple[C, int32] = (d, 1)
    let (q, _) = t
    print(q.c)
    let C { c: inner } = c
    print(inner)
    print(c == c)
    print(c is d)
    print(c.n ?? '-')
    let m: map[string, C] = {'k': c}
    print(m.get('k', C()).c)
    a.a += 3
    print(d.a)
    let every: list[Z] = [d, Z()]
    for e in every:
        print(e.z)
""",
        "c1+c1+\nc1++c1++\n<c1++> <c1++>\n5\n1.5\n2.5\n[1, 2]\nc1++\nhold\nc1\nhold\nhold\ntrue\ntrue\nn1\nhold\n8\n[1, 2]\n[1]\n",
    )


def test_generic_and_imported_bases_share_one_object(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: the bases come from another module.
    (tmp_path / "m.sl").write_text(
        """export class A:
    pub a: int32
    fn new(a: int32):
        self.a = a
    pub fn geta(self) -> int32:
        return self.a
export class C[T]:
    pub c: T
    fn new(c: T):
        self.c = c
    pub fn getc(self) -> T:
        return self.c
    pub fn setc(self, c: T) -> C[T]:
        self.c := c
        return self
    pub fn name(self) -> string:
        return 'C'
export fn readc[T](c: C[T]) -> T:
    return c.c
export fn plain(a: A) -> int32:
    return a.a
"""
    )
    run_with_asan(
        tmp_path,
        """from m import A, C, readc, plain
class D[T](A, C[T]):
    pub d: list[T]
    fn new(a: int32, c: T, d: list[T]):
        super(a=a, c=c)
        self.d = d
    pub override fn name(self) -> string:
        return `D{super.name()}`
class S(D[string]):
    fn new():
        super(a=4, c=`s{1}`, d=[`l{1}`])
fn main() -> None:
    let d = D[string](1, `x{1}`, [`q{1}`])
    print(plain(d))
    print(readc[string](d))
    let c: C[string] = d
    c.setc(`y{1}`)
    print(c.getc())
    print(c.name())
    print(d.c)
    print(d.d)
    let s = S()
    let t: C[string] = s
    print(t.c)
    print(t.setc('w').c)
    print(plain(s))
    print(s.geta())
    print(s.d)
""",
        "1\nx1\ny1\nDC\ny1\n[q1]\ns1\nw\n4\n4\n[l1]\n",
    )


def test_effects_tasks_and_generators_of_displaced_bases(tmp_path):
    # docs/examples/04-expert/20-effects.sl: a suspended method keeps the object of its base.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> int32:
        ...
class A:
    pub a: string = `a{1}`
    fn ea(self) -> string & {Ask}:
        let n = perform Ask.ask()
        self.a := `{self.a}{n}`
        return self.a
class C:
    pub c: string = `c{1}`
    fn ec(self) -> string & {Ask}:
        let n = perform Ask.ask()
        self.c := `{self.c}{n}`
        return self.c
    async fn later(self) -> string:
        return self.c
    fn gen(self) -> Iterator[string]:
        yield self.c
        yield `{self.c}!`
class D(A, C):
    pub d: int32 = 1
    override fn ec(self) -> string & {Ask}:
        let s = super.ec()
        return `{s}d`
fn useA(a: A) -> string & {Ask}:
    return a.ea()
fn useC(c: C) -> string & {Ask}:
    return c.ec()
fn each(c: C) -> Result[None, PipelineError]:
    for x in c.gen():
        print(x)
    return Ok(None)
async fn main() -> None:
    let d = D()
    let r = handle useA(d):
        effect Ask.ask() => resume 3
    print(r)
    let q = handle useC(d):
        effect Ask.ask() => resume 4
    print(q)
    let z = handle d.ea():
        effect Ask.ask() => resume 5
    print(z)
    let c: C = d
    print(await c.later())
    let done = each(c)
    print(d.a)
    let p = handle useC(C()):
        effect Ask.ask() => resume 6
    print(p)
""",
        "a13\nc14d\na135\nc14\nc14\nc14!\na135\nc16\n",
    )


def test_an_effectful_constructor_fills_displaced_fields(tmp_path):
    # docs/examples/04-expert/20-effects.sl: the constructor of one base performs.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> int32:
        ...
class A:
    pub a: int32
    fn new(a: int32) -> Self & {Ask}:
        self.a = a + perform Ask.ask()
class C:
    pub c: string
    fn new(c: string):
        self.c = c
class D(C, A):
    pub d: int32
    fn new(c: string, a: int32, d: int32) -> Self & {Ask}:
        super(c=c, a=a)
        self.d = d
fn mk() -> int32 & {Ask}:
    let d = D(`c{1}`, 2, 3)
    let a: A = d
    let c: C = d
    print(c.c)
    print(d.d)
    return a.a
fn main() -> None:
    let r = handle mk():
        effect Ask.ask() => resume 40
    print(r)
""",
        "c1\n3\n42\n",
    )


def test_abstract_bases_share_one_object(tmp_path):
    # docs/examples/02-intermediate/11b-abstract-classes.sl: also through a junction.
    run_with_asan(
        tmp_path,
        """abstract class Shape:
    pub name: string
    fn new(name: string):
        self.name = name
    fn area(self) -> int32:
        ...
    fn info(self) -> string:
        return `{self.name} {self.area()}`
abstract class Colored:
    pub color: string
    fn new(color: string):
        self.color = color
    fn paint(self) -> string:
        ...
class Sq(Shape, Colored):
    pub side: int32
    fn new(name: string, color: string, side: int32):
        super(name=name, color=color)
        self.side = side
    override fn area(self) -> int32:
        return self.side * self.side
    override fn paint(self) -> string:
        return `{self.color}/{self.name}`
fn main() -> None:
    let s: Shape = Sq(`sq{1}`, `red{2}`, 3)
    print(s.info())
    print(s.name)
    let c: Colored = Sq('a', `blue{2}`, 3)
    print(c.color)
    print(c.paint())
    let j = any(c, c)
    print(j.color)
    print(j.paint())
""",
        "sq1 9\nsq1\nblue2\nblue2/a\nany('blue2', 'blue2')\nany('blue2/a', 'blue2/a')\n",
    )


def test_generic_methods_of_two_bases(tmp_path):
    # docs/examples/02-intermediate/15-constructors-and-c3.sl: each base has its own slot for a generic method.
    run_with_asan(
        tmp_path,
        """class A:
    pub a: int32 = 1
    fn ge[T](self, t: T) -> list[T]:
        return [t]
class C:
    pub c: int32 = 2
    fn ge[T](self, t: T) -> list[T]:
        return [t, t, t]
class D(A, C):
    pub d: int32 = 3
class E(D):
    override fn ge[T](self, t: T) -> list[T]:
        return []
fn main() -> None:
    let d = D()
    let a: A = d
    let c: C = d
    print(a.ge(1))
    print(c.ge(2))
    print(d.ge(3))
    let e: C = E()
    print(e.ge('x'))
    print(C().ge(4))
""",
        "[1]\n[2]\n[3]\n[]\n[4, 4, 4]\n",
    )


def test_constructors_fill_the_layout_of_the_last_subclass(tmp_path):
    # docs/examples/02-intermediate/15-constructors-and-c3.sl: `super` runs two levels up.
    run_with_asan(
        tmp_path,
        """class A:
    pub a: int32
    fn new(a: int32):
        self.a = a
        print(self.geta())
    fn geta(self) -> int32:
        return self.a
class C:
    pub c: list[string]
    fn new(c: list[string]):
        self.c = c
        self.c.append('new')
    fn getc(self) -> list[string]:
        return self.c
class M(A, C):
    pub m: string
    fn new(a: int32, c: list[string], m: string):
        super(a=a, c=c)
        self.m = m
class N(M):
    pub n: string
    fn new(n: string):
        super(a=5, c=[n], m=`m{n}`)
        self.n = n
fn main() -> None:
    let n = N(`n{1}`)
    let a: A = n
    let c: C = n
    let m: M = n
    print(a.a)
    print(a.geta())
    print(c.c)
    print(c.getc())
    print(m.m)
    print(n.n)
    print(a is m)
    let j = any(a, m)
    print(j.a)
""",
        "5\n5\n5\n[n1, new]\n[n1, new]\nmn1\nn1\ntrue\nany(5, 5)\n",
    )


def test_two_imported_bases_with_one_generic_method(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: `Both` fills the slot of `Right.name` with `Left.name`.
    (tmp_path / "sides.sl").write_text(
        """export class Left:
    pub l: int32 = 1
    pub fn name[W](self, w: W) -> string:
        return `left {self.l}`
export class Right:
    pub r: int32 = 2
    pub fn name[W](self, w: W) -> string:
        return `right {self.r}`
"""
    )
    run_with_asan(
        tmp_path,
        """from sides import Left, Right
class Both(Left, Right):
    pub b: int32 = 3
fn main() -> None:
    let right: Right = Both()
    print(right.name(1))
    let left: Left = Both()
    print(left.name('x'))
    print(Right().name(true))
""",
        "left 1\nleft 1\nright 2\n",
    )


def test_junction_calls_methods_of_every_base(tmp_path):
    # docs/examples/03-advanced/18-junctions.sl: a member is used as the base that declares the method.
    run_with_asan(
        tmp_path,
        """class A[T]:
    pub n: int32 = 1
    pub l: list[T] = []
    pub fn own(self) -> int32:
        return self.n
    pub fn put[V](self, v: V, t: T) -> int32:
        return int32(len([v, v]))
class P:
    pub p: int32 = 2
    pub fn pp(self) -> string:
        return `p{self.p}`
class B(P, A[int32]):
    pub b: int32 = 3
class S(A[string]):
    pub s: int32 = 4
class Q(P):
    pub q: int32 = 5
class G[X](P, A[list[X]]):
    pub g: int32 = 6
fn main() -> None:
    let j: all[B] = all(B(), B())
    print(j.own())
    print(j.pp())
    print(j.put('k', 7))
    let s = any(S(), S())
    print(s.own())
    let q = any(Q(), Q())
    print(q.pp())
    let g = all(G[string](), G[string]())
    print(g.own())
    print(g.put(1, ['z']))
    print(g.n)
""",
        "all(1, 1)\nall('p2', 'p2')\nall(2, 2)\nany(1, 1)\nany('p2', 'p2')\nall(1, 1)\nall(2, 2)\nall(1, 1)\n",
    )


def test_junction_calls_methods_of_imported_bases(tmp_path):
    # docs/examples/03-advanced/18-junctions.sl: the base has the name of a class of this module.
    (tmp_path / "m.sl").write_text(
        """export class A[T]:
    pub n: T
    fn new(n: T):
        self.n = n
    pub fn own(self) -> T:
        return self.n
export class P:
    pub p: int32 = 2
    pub fn pp(self) -> int32:
        return self.p
"""
    )
    run_with_asan(
        tmp_path,
        """from m import A as Base, P
class A(P, Base[string]):
    fn new(n: string):
        super(n=n)
class B(A):
    fn new():
        super(`b{1}`)
    pub override fn own(self) -> string:
        return `{super.own()}!`
fn main() -> None:
    let j: any[A] = any(A('x'), A('y'))
    print(j.own())
    print(j.pp())
    let b = all(B(), B())
    print(b.own())
""",
        "any('x', 'y')\nany(2, 2)\nall('b1!', 'b1!')\n",
    )
