"""Inheritance from generic classes, as in docs/examples/03-advanced/20-generics.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_an_inherited_generic_method_uses_self_as_its_base_class(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: `self` is a `Box[T]` in a method of `Box[T]`, also when a subclass runs it.
    run_with_asan(
        tmp_path,
        """class Box[T]:
    pub value: T

    fn new(value: T):
        self.value = value

    fn me(self) -> Box[T]:
        return self

    fn also(self) -> Self:
        return self

    fn opt(self) -> Option[Box[T]]:
        return self

    fn listed(self) -> list[Box[T]]:
        return [self]

    fn pair(self) -> tuple[Box[T], int32]:
        return (self, 1)

    fn loc(self) -> Box[T]:
        let b: Box[T] = self
        return b

    fn pick(self, other: Box[T], n: int32) -> Box[T]:
        return n == 0 ? self : other

    fn res(self) -> Result[Box[T], string]:
        return Ok(self)

    fn give(self) -> T:
        return take[T](self)

    fn name(self) -> string:
        return 'box'

fn take[T](b: Box[T]) -> T:
    return b.value

class Named[T](Box[T]):
    pub tag: string
    fn new(value: T, tag: string):
        super(value)
        self.tag = tag

    override fn name(self) -> string:
        return self.tag

class Fixed(Box[string]):
    fn new():
        super(`f{1}`)

    override fn name(self) -> string:
        return 'fixed'

fn main() -> None:
    let n = Named[int32](4, `t{1}`)
    print(`{n.me().value} {n.me().name()}`)
    print(`{n.also().value} {n.also().name()}`)
    print((n.opt() ?? n).name())
    for b in n.listed():
        print(b.name())
    let (p, k) = n.pair()
    print(`{p.name()} {k}`)
    print(n.loc().name())
    print(`{n.pick(Box[int32](9), 0).name()} {n.pick(Box[int32](9), 1).name()}`)
    match n.res():
        Ok(b) => print(b.name())
        Err(e) => print(e)
    print(n.give())
    print(n.me().me().name())
    let f = Fixed()
    print(`{f.me().value} {f.also().name()} {f.loc().name()} {f.give()}`)
    for b in f.listed():
        print(b.name())
""",
        "4 t1\n4 t1\nt1\nt1\nt1 1\nt1\nt1 box\nt1\n4\nt1\nf1 fixed fixed f1\nfixed\n",
    )


def test_an_inherited_generic_method_returns_self_from_a_task(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: the same for async methods and generators.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask(q: string) -> int32:
        ...

class Box[T]:
    pub value: T

    fn new(value: T):
        self.value = value

    fn me(self) -> Box[T] & {Ask}:
        let n = perform Ask.ask('q')
        return self

    fn both(self, n: int32) -> Box[T] & {Ask}:
        let k = perform Ask.ask('q')
        let b: Box[T] = self
        return b.keep(b)

    fn keep(self, b: Box[T]) -> Box[T]:
        return b

    async fn later(self) -> Box[T]:
        return self

    fn each(self) -> Iterator[Box[T]]:
        yield self
        yield self

    fn name(self) -> string:
        return 'box'

class Named[T](Box[T]):
    fn new(value: T):
        super(value)

    override fn name(self) -> string:
        return 'named'

fn show(n: Named[string]) -> Result[None, PipelineError]:
    for x in n.each():
        print(x.name())
    return Ok(None)

async fn main() -> None:
    let n = Named[string](`a{1}`)
    let l = await n.later()
    print(`{l.value} {l.name()}`)
    let done = show(n)
""",
        "a1 named\nnamed\nnamed\n",
    )


def test_generic_super_calls_pass_their_type_arguments_down(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: each class names its type parameters in its own way.
    run_with_asan(
        tmp_path,
        """class Box[A]:
    pub value: A
    pub n: int32 = 3

    fn new(value: A):
        self.value = value

    pub fn get(self) -> A:
        return self.value

class Mid[A, B](Box[B]):
    pub extra: list[A]
    fn new(extra: list[A], value: B):
        super(value)
        self.extra = extra

class Low[B, A](Mid[B, tuple[A, B]]):
    fn new(b: B, a: A):
        super([b, b], (a, b))

class Named[T](Low[T, string]):
    pub t: T
    fn new(t: T):
        super(t, `s{1}`)
        self.t = t

class Last(Named[string]):
    fn new():
        super(`z{2}`)

fn main() -> None:
    let n = Named[int32](4)
    print(n.value)
    print(n.get())
    print(n.extra)
    print(n.t)
    let l = Last()
    print(l.value)
    print(l.extra)
    print(l.t)
    print(l.n)
""",
        "(s1, 4)\n(s1, 4)\n[4, 4]\n4\n(s1, z2)\n[z2, z2]\nz2\n3\n",
    )


def test_generic_bases_without_a_constructor_get_their_defaults(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: fields with defaults need no constructor in a generic base.
    run_with_asan(
        tmp_path,
        """class Box[A]:
    pub items: list[A] = []
    pub first: Option[A]

    fn add(self, a: A) -> None:
        self.items.append(a)
        self.first := a

class Mid[A](Box[A]):
    pub m: int32 = 2

class Named[T](Mid[T]):
    pub k: T
    fn new(k: T):
        self.k = k

class Deep[T](Named[T]):
    fn new(k: T):
        super(k)

fn main() -> None:
    let n = Named[string](`k{1}`)
    n.add('a')
    n.add(`b{2}`)
    print(n.items)
    print(n.first ?? 'x')
    print(n.m)
    print(n.k)
    let d = Deep[int32](7)
    d.add(3)
    print(d.items)
    print(d.k)
    print(d.m)
""",
        "[a, b2]\nb2\n2\nk1\n[3]\n7\n2\n",
    )


def test_a_generic_constructor_of_an_imported_base_runs_in_the_subclass(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: three modules, each with one level of the hierarchy.
    (tmp_path / "base.sl").write_text(
        """export class Box[A]:
    pub value: A
    fn new(value: A):
        self.value = value
    pub fn get(self) -> A:
        return self.value
"""
    )
    (tmp_path / "mid.sl").write_text(
        """from base import Box
export class Mid[A](Box[list[A]]):
    fn new(value: A):
        super([value])
"""
    )
    run_with_asan(
        tmp_path,
        """from mid import Mid

class Named[T](Mid[T]):
    fn new(value: T):
        super(value)

class Other(Mid[string]):
    fn new():
        super(`q{1}`)

fn main() -> None:
    print(Named[int32](4).value)
    print(Named[string](`x{1}`).get())
    print(Other().get())
    let m = Mid[string]('w')
    print(m.get())
""",
        "[4]\n[x1]\n[q1]\n[w]\n",
    )


def test_an_imported_constructor_keeps_the_types_of_its_body(tmp_path):
    # docs/examples/02-intermediate/16-implicit-self-and-positional-super.sl: `super` runs an imported constructor.
    (tmp_path / "base.sl").write_text(
        """fn twice(n: int32) -> int32:
    return n * 2
export class Box:
    pub value: int32
    pub l: list[int32]
    fn new(value: int32, l: list[int32]):
        let k = twice(value) + 1
        self.value = k
        if k > 3:
            self.l = [k, int32(len(l))]
        else:
            self.l = []
"""
    )
    run_with_asan(
        tmp_path,
        """from base import Box
class Named(Box):
    fn new(value: int32):
        super(value, [])
fn main() -> None:
    print(Named(4).value)
    print(Named(4).l)
""",
        "9\n[9, 0]\n",
    )


def test_super_calls_cross_three_modules(tmp_path):
    # docs/examples/02-intermediate/16-implicit-self-and-positional-super.sl: `super` runs an imported constructor.
    (tmp_path / "base.sl").write_text(
        """export class Box:
    pub value: int32
    fn new(value: int32):
        self.value = value
"""
    )
    (tmp_path / "mid.sl").write_text(
        """from base import Box
export class Mid(Box):
    fn new(value: int32):
        super(value + 1)
"""
    )
    run_with_asan(
        tmp_path,
        """from mid import Mid
class Named(Mid):
    fn new(value: int32):
        super(value)
fn main() -> None:
    print(Named(4).value)
""",
        "5\n",
    )


def test_a_class_implements_a_protocol_with_methods_of_an_imported_generic_base(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: also `to_string`, which interpolation calls through a protocol.
    (tmp_path / "shapes.sl").write_text(
        """export protocol Named:
    fn name(self) -> string:
        ...
export protocol Holder[T]:
    fn get(self) -> T:
        ...
export fn show(n: Named) -> string:
    return n.name()
export class Box[T]:
    pub value: T
    pub fn new(value: T):
        self.value = value
    pub fn to_string(self) -> string:
        return 'box'
    pub fn name(self) -> string:
        return 'n-box'
    pub fn get(self) -> T:
        return self.value
export class Mid[A](Box[list[A]]):
    fn new(value: A):
        super([value])
"""
    )
    run_with_asan(
        tmp_path,
        """import shapes
from shapes import Box, Mid, Holder, show

class Sub(Box[string]):
    fn new():
        super('s')

class Gen[T](Box[T]):
    fn new(v: T):
        super(v)

class Deep[T](Mid[T]):
    fn new(v: T):
        super(v)
    pub override fn name(self) -> string:
        return 'deep'

fn read[T](h: Holder[T]) -> T:
    return h.get()

fn main() -> None:
    let a = Sub()
    let b = Gen[int32](1)
    let c = Deep[string]('x')
    let d = Mid[int32](2)
    print(`{a} {b} {c} {d}`)
    print(Sub().to_string())
    print(show(Sub()))
    print(show(Gen[int32](4)))
    print(show(Deep[string](`d{1}`)))
    let h: Holder[string] = Sub()
    print(h.get())
    let g: Holder[list[string]] = Deep[string](`d{1}`)
    print(g.get())
""",
        "box box box box\nbox\nn-box\nn-box\ndeep\ns\n[d1]\n",
    )


def test_a_default_that_super_leaves_out_ignores_a_parameter_of_the_same_name(tmp_path):
    # docs/examples/02-intermediate/15-constructors-and-c3.sl
    run_with_asan(
        tmp_path,
        """class A:
    pub n: int32

    fn new(n: int32 = 5):
        self.n = n

class B(A):
    fn new(n: int32):
        super()

class C(B):
    fn new():
        super(7)

class T:
    pub items: list[string]

    fn new(items: list[string] = ['d']):
        self.items = items

class U(T):
    fn new(items: int32):
        super()

class X(U):
    fn new():
        super(1)

fn main() -> None:
    print(C().n)
    print(X().items)
""",
        "5\n[d]\n",
    )
