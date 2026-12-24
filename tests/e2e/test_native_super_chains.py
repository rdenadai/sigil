"""Cooperative `super` and conversions to a base, as in docs/examples/02-intermediate/11d-c3-next-method-resolution.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_super_follows_the_order_of_a_subclass(tmp_path):
    # docs/examples/02-intermediate/11d-c3-next-method-resolution.sl: a subclass of `Diamond` keeps its chain.
    run_with_asan(
        tmp_path,
        """class Root:
    fn d(self) -> string:
        return 'root'
class Left(Root):
    pub l: string = 'L'
    override fn d(self) -> string:
        return `{super.d()} {self.l}`
class Right(Root):
    pub r: string = 'R'
    override fn d(self) -> string:
        return `{super.d()} {self.r}`
class Dia(Left, Right):
    pub x: int32 = 1
class Low(Dia):
    pub y: int32 = 1
class Lower(Low):
    override fn d(self) -> string:
        return `{super.d()} lower`
class Solo(Left):
    pub q: int32 = 1
fn main() -> None:
    print(Dia().d())
    print(Low().d())
    print(Lower().d())
    let l: Left = Lower()
    print(l.d())
    print(l.l)
    print(Solo().d())
    print(Left().d())
""",
        "root R L\nroot R L\nroot R L lower\nroot R L lower\nL\nroot L\nroot L\n",
    )


def test_super_follows_the_order_across_modules(tmp_path):
    # docs/examples/02-intermediate/11d-c3-next-method-resolution.sl: the cooperating classes are imported.
    (tmp_path / "m.sl").write_text(
        """export class Root:
    pub fn d(self) -> string:
        return 'root'
export class Left(Root):
    pub l: string = 'L'
    pub override fn d(self) -> string:
        return `{super.d()} {self.l}`
export class Right(Root):
    pub r: string = 'R'
    pub override fn d(self) -> string:
        return `{super.d()} {self.r}`
export class Dia(Left, Right):
    pub x: int32 = 1
"""
    )
    run_with_asan(
        tmp_path,
        """from m import Left, Right, Dia
class Mine(Left, Right):
    pub x: int32 = 1
class Low(Dia):
    pub y: int32 = 1
fn main() -> None:
    print(Dia().d())
    print(Mine().d())
    print(Low().d())
""",
        "root R L\nroot R L\nroot R L\n",
    )


def test_super_finds_a_method_past_the_first_base(tmp_path):
    # docs/examples/02-intermediate/11d-c3-next-method-resolution.sl: the first base has no such method, and the second is generic.
    run_with_asan(
        tmp_path,
        """class C[T]:
    pub c: T
    fn new(c: T):
        self.c = c
    fn getc(self) -> T:
        return self.c
class A:
    pub a: int32 = 1
class D[X](A, C[list[X]]):
    fn new(c: list[X]):
        super(c=c)
    override fn getc(self) -> list[X]:
        let b: list[X] = super.getc()
        return [...b, ...b]
fn main() -> None:
    let c: C[list[string]] = D[string](['q'])
    print(c.getc())
""",
        "[q, q]\n",
    )


def test_a_subclass_converts_to_every_base(tmp_path):
    # docs/examples/02-intermediate/11-classes.sl: a base two levels up, inside Option, Result, Union, and tuples.
    run_with_asan(
        tmp_path,
        """class A:
    pub a: int32 = 1
class B(A):
    pub b: int32 = 2
class G[T]:
    pub g: list[T] = []
class H[T](G[T], B):
    pub h: int32 = 3
class I(H[string]):
    pub i: int32 = 4
fn o(x: Option[A]) -> int32:
    return match x:
        None => 0
        a: A => a.a
fn u(x: Union[A, string]) -> int32:
    return match x:
        a: A => a.a
        s: string => 9
fn g(x: Option[G[string]]) -> int32:
    return match x:
        None => 0
        a: G[string] => int32(len(a.g))
fn r() -> Result[A, string]:
    return Ok(I())
fn rg() -> Option[G[string]]:
    return I()
fn main() -> None:
    let i = I()
    print(o(i))
    print(o(H[string]()))
    print(o(B()))
    print(u(i))
    print(u(B()))
    print(g(i))
    print(g(H[string]()))
    print(g(rg()))
    match r():
        Ok(a) => print(a.a)
        Err(e) => print(e)
    let m: map[string, A] = {'x': i}
    let l: list[Option[A]] = [i, None]
    print(len(l))
    let t: tuple[A, G[string]] = (i, i)
    let (x, y) = t
    print(x.a)
    print(y.g)
""",
        "1\n1\n1\n1\n1\n0\n0\n0\n1\n2\n1\n[]\n",
    )


def test_an_imported_chain_passes_a_hidden_base(tmp_path):
    # docs/examples/02-intermediate/11d-c3-next-method-resolution.sl: `Root` is not a name in the module of `Left`.
    (tmp_path / "m0.sl").write_text(
        """export class Root:
    pub fn chain(self) -> string:
        return 'root'
export class Mid(Root):
    pub m: int32 = 1
"""
    )
    (tmp_path / "m1.sl").write_text(
        """from m0 import Mid
export class Left(Mid):
    pub l: int32 = 2
    pub fn own(self) -> int32:
        return self.l
    pub override fn chain(self) -> string:
        return `{super.chain()} left{self.own()}`
export class Right:
    pub r: int32 = 3
"""
    )
    run_with_asan(
        tmp_path,
        """from m1 import Left, Right
class Both(Right, Left):
    pub b: int32 = 4
fn main() -> None:
    print(Both().chain())
    let right: Right = Both()
    print(right.r)
""",
        "root left2\n3\n",
    )


def test_an_imported_chain_performs_between_its_calls(tmp_path):
    # docs/examples/02-intermediate/11d-c3-next-method-resolution.sl: each call of the chain suspends.
    (tmp_path / "m.sl").write_text(
        """effect Ask:
    fn ask() -> int32:
        ...
export class Root:
    pub fn chain(self) -> string & {Ask}:
        return 'root'
export class Left(Root):
    pub l: int32 = 2
    pub override fn chain(self) -> string & {Ask}:
        return `{super.chain()} left{perform Ask.ask()} {self.l}`
export class Right(Root):
    pub r: int32 = 3
    pub override fn chain(self) -> string & {Ask}:
        return `{super.chain()} right{perform Ask.ask()} {self.r}`
export Ask
"""
    )
    run_with_asan(
        tmp_path,
        """from m import Ask, Left, Right
class Both(Left, Right):
    pub b: int32 = 4
fn main() -> None:
    let both = Both()
    let text = handle both.chain():
        effect Ask.ask() => resume 7
    print(text)
""",
        "root right7 3 left7 2\n",
    )


def test_an_omitted_super_uses_the_defaults_in_every_subclass(tmp_path):
    # docs/examples/02-intermediate/15-constructors-and-c3.sl: `M` keeps its `a`, and `A` uses the default.
    run_with_asan(
        tmp_path,
        """fn show(n: int32) -> string:
    print(`eval {n}`)
    return `v{n}`
class A:
    pub a: string = ''
    fn new(a: string = 'default'):
        self.a := a
class M(A):
    pub m: string = ''
    fn new(a: string):
        self.m := a
class B(M):
    pub b: int32 = 0
    fn new(b: int32):
        super(show(b))
        self.b := b
class Tail(B):
    pub t: int32 = 0
class Spread(M):
    pub s: int32 = 0
    fn new(a: string):
        super(...(a,))
fn main() -> None:
    for x in [M(`m{0}`), B(1), Tail(2), Spread(`s{3}`)]:
        print(`{x.a} {x.m}`)
""",
        "eval 1\neval 2\ndefault m0\ndefault v1\ndefault v2\ndefault s3\n",
    )


def test_an_effectful_constructor_does_not_take_the_value_of_another(tmp_path):
    # docs/examples/04-expert/20-effects.sl: `A` performs, and its `a` is not the one of `M`.
    run_with_asan(
        tmp_path,
        """effect Log:
    fn write(m: string) -> int32:
        ...
class A:
    pub a: int32 = 0
    fn new(a: int32 = 9) -> Self & {Log}:
        let k = perform Log.write('A')
        self.a := a
class M(A):
    pub m: int32 = 5
    fn new(a: int32) -> Self & {Log}:
        self.m := a
class B(M):
    pub b: int32 = 0
    fn new(b: int32) -> Self & {Log}:
        super(b)
        self.b := b
class G(B):
    pub g: int32 = 0
    fn new(a: int32) -> Self & {Log}:
        super(a)
fn f(n: int32) -> int32 & {Log}:
    let x = B(n)
    return x.a
fn g(n: int32) -> int32 & {Log}:
    let x = G(n)
    return x.a
fn h(n: int32) -> int32 & {Log}:
    let x = M(n)
    return x.a
fn main() -> None:
    let a = handle f(1):
        effect Log.write(m) => resume 7
    print(a)
    let c = handle h(1):
        effect Log.write(m) => resume 7
    print(c)
    let b = handle g(1):
        effect Log.write(m) => resume 7
    print(b)
""",
        "9\n9\n9\n",
    )
