"""Methods, bases, and defaults of specialized classes, as in docs/examples/03-advanced/20-generics.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_an_imported_override_of_a_generic_method_keeps_its_slot(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: each module sees other calls of the generic methods of `B`.
    (tmp_path / "m0.sl").write_text(
        """export class A:
    pub a: int32 = 1
    pub fn f[V](self, v: V) -> string:
        return 'Af'
export class B(A):
    pub fn g[V](self, v: V) -> int32:
        return 7
    pub override fn f[V](self, v: V) -> string:
        return 'Bf'
"""
    )
    run_with_asan(
        tmp_path,
        """from m0 import A, B
fn main() -> None:
    let b = B()
    print(b.g[int32](1))
    print(b.f[string]('x'))
    let a: A = b
    print(a.f[bool](true))
""",
        "7\nBf\nBf\n",
    )


def test_a_class_known_only_as_a_result_keeps_its_slots(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: the program never imports `K`.
    (tmp_path / "base.sl").write_text(
        """export class K:
    pub k: int32
    fn new(k: int32):
        self.k = k
    pub fn a[V](self, v: V) -> string:
        return 'a'
    pub fn b[V](self, v: V) -> string:
        return 'b'
export fn mk() -> K:
    return K(2)
export fn other() -> string:
    return K(1).a[string]('x')
"""
    )
    run_with_asan(
        tmp_path,
        """from base import mk, other
fn main() -> None:
    print(mk().b[int32](1))
    print(other())
""",
        "b\na\n",
    )


def test_super_methods_take_the_arguments_of_the_base(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: `super.f()` of `Box[list[T]]` gives a `list[T]`.
    run_with_asan(
        tmp_path,
        """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn f(self) -> T:
        return self.v
    fn pick(self, x: T, y: T) -> T:
        return y
class Sub[T](Box[list[T]]):
    fn new(v: T):
        super([v])
    override fn f(self) -> list[T]:
        return super.f()
    fn h(self) -> list[T]:
        return super.pick(super.f(), super.f())
class S2(Box[string]):
    fn new():
        super(`s{1}`)
    fn h(self) -> string:
        return super.f()
class P[A, B]:
    pub a: A
    pub b: B
    fn new(a: A, b: B):
        self.a = a
        self.b = b
    fn fa(self) -> A:
        return self.a
class Q[A, B](P[B, A]):
    fn new(a: A, b: B):
        super(b, a)
    override fn fa(self) -> B:
        let x: B = super.fa()
        return x
fn main() -> None:
    print(Sub[string](`q{1}`).f())
    print(Sub[int32](4).h())
    print(S2().h())
    print(Q[int32, string](1, `w{1}`).fa())
""",
        "[q1]\n[4]\ns1\nw1\n",
    )


def test_super_runs_below_the_class_that_calls_it(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: `Low` inherits a method that calls `super`.
    run_with_asan(
        tmp_path,
        """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn n(self) -> int32:
        return 1
class Sub[T](Box[T]):
    fn new(v: T):
        super(v)
    override fn n(self) -> int32:
        return super.n() + 1
class Low[U](Sub[list[U]]):
    fn new(v: U):
        super([v])
class Lower(Low[string]):
    fn new():
        super('a')
fn main() -> None:
    print(Low[int32](1).n())
    print(Lower().n())
    let b: Box[list[string]] = Lower()
    print(b.n())
""",
        "2\n2\n2\n",
    )


def test_a_class_may_have_the_name_of_an_indirect_base(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: both modules have a `Box`.
    (tmp_path / "base.sl").write_text(
        """export class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    pub fn get(self) -> T:
        return self.v
    pub fn n(self) -> string:
        return 'box'
export class Mid[T](Box[list[T]]):
    fn new(v: T):
        super([v])
"""
    )
    run_with_asan(
        tmp_path,
        """from base import Mid
class Box[T](Mid[T]):
    pub w: T
    fn new(w: T):
        super(w)
        self.w = w
    pub override fn n(self) -> string:
        return `{super.n()} mine`
fn main() -> None:
    let b = Box[string](`x{1}`)
    print(b.get())
    print(b.v)
    print(b.w)
    print(b.n())
""",
        "[x1]\n[x1]\nx1\nbox mine\n",
    )


def test_open_bodies_build_a_class_with_an_effectful_constructor(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: the constructor of `E[T]` performs.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> int32:
        ...
class E[T]:
    pub v: T
    pub n: int32
    fn new(v: T, n: int32) -> Self & {Ask}:
        self.v = v
        self.n = n + perform Ask.ask()
fn mk[T](v: T) -> int32 & {Ask}:
    let e = E[T](v, 1)
    return e.n
class U[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    fn go(self) -> int32 & {Ask}:
        let e = E[T](self.v, 2)
        return e.n
fn main() -> None:
    let r = handle mk(`a{1}`):
        effect Ask.ask() => resume 5
    print(r)
    let u = U[string](`b{1}`)
    let s = handle u.go():
        effect Ask.ask() => resume 6
    print(s)
""",
        "6\n8\n",
    )


def test_a_specialization_named_only_in_a_method_signature(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: no value of the type exists.
    (tmp_path / "m.sl").write_text(
        """export class Box[T]:
    pub v: list[T] = []
    pub fn n(self) -> int32:
        return int32(len(self.v))
"""
    )
    run_with_asan(
        tmp_path,
        """from m import Box
class C:
    pub n: int32 = 1
    pub fn m(self, x: Box[string]) -> int32:
        return x.n()
    pub fn o(self, x: Option[Box[int32]]) -> int32:
        return 1
fn main() -> None:
    print(C().o(None))
""",
        "1\n",
    )


def test_a_subclass_converts_to_a_base_imported_with_as(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: the base is `Box` in its module and `B` here.
    (tmp_path / "m.sl").write_text(
        """export class Box[T]:
    pub v: list[T] = []
"""
    )
    run_with_asan(
        tmp_path,
        """from m import Box as B
class S[T](B[T]):
    pub n: int32 = 1
class R(B[string]):
    pub n: int32 = 1
fn f(b: B[string]) -> int32:
    return int32(len(b.v))
fn main() -> None:
    print(f(S[string]()))
    print(f(R()))
    let x: B[int32] = S[int32]()
    print(x.v)
""",
        "0\n0\n[]\n",
    )


def test_defaults_call_generic_functions_of_their_module(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: functions, methods, and constructors.
    (tmp_path / "m.sl").write_text(
        """export class Box[T]:
    pub v: list[T] = []
export fn cnt[T](v: T) -> int32:
    let b = Box[T]()
    b.v.append(v)
    return int32(len(b.v))
export fn use[T](v: T, n: int32 = cnt('a'), k: Box[int32] = Box[int32]()) -> int32:
    return n + int32(len(k.v))
export class W[T]:
    pub w: list[T] = []
    pub fn m(self, n: int32 = cnt([1]), z: int32 = use(true)) -> int32:
        return n + z
"""
    )
    run_with_asan(
        tmp_path,
        """from m import use, W
fn g[T](v: T) -> int32:
    return use(v) + W[T]().m()
class S[T](W[T]):
    fn new(n: int32 = use(1.5)):
        print(n)
fn main() -> None:
    print(use(1))
    print(g(2))
    let s = S[string]()
    print(s.m())
""",
        "1\n3\n1\n2\n",
    )


def test_defaults_use_the_type_arguments_of_their_declaration(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: every declaration names its type parameters in its own way.
    run_with_asan(
        tmp_path,
        """class Box[T]:
    pub v: list[T] = []
    fn new(k: int32 = cnt(Box[T].mk())):
        print(k)
    pub static fn mk() -> list[T]:
        return []
    fn m(self, w: list[T] = Box[T].mk(), o: Option[T] = None) -> int32:
        return int32(len(w)) + 1
    fn g[U](self, u: U, h: Hold[U, T] = Hold[U, T]()) -> string:
        h.a.append(u)
        return `{len(h.a)}{len(h.b)}`
class Hold[A, B]:
    pub a: list[A] = []
    pub b: list[B] = []
fn cnt[X](v: list[X]) -> int32:
    return int32(len(v)) + 5
class Sub[Q](Box[tuple[Q, Q]]):
    fn new():
        super()
    fn sm(self) -> int32:
        return super.m() + 10
fn use[Z](z: Z) -> int32:
    return Box[Z](0).m() + Sub[Z]().m() + Sub[Z]().sm()
fn main() -> None:
    print(use('a'))
    print(Box[int32](1).g('k'))
    print(Sub[string]().g(3))
""",
        "0\n5\n5\n13\n1\n10\n5\n10\n",
    )


def test_constructor_defaults_of_an_imported_base(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: `super` leaves the argument out.
    (tmp_path / "m.sl").write_text(
        """fn cnt[X](v: X) -> int32:
    return int32(len([v, v]))
export class A[T]:
    pub a: int32
    pub l: list[T]
    fn new(l: list[T], a: int32 = cnt('z')):
        self.l = l
        self.a = a
export class N:
    pub a: int32
    fn new(a: int32 = cnt(2.5) + 1):
        self.a = a
"""
    )
    run_with_asan(
        tmp_path,
        """from m import A, N
class S[Q](A[Q]):
    fn new(q: Q):
        super([q])
class K(N):
    fn new():
        super()
fn main() -> None:
    print(S[string]('x').a)
    print(K().a)
""",
        "2\n3\n",
    )


def test_two_imported_classes_with_one_name(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: `Deep` is the `Box` of `m1`, and has the `Box` of `m0` as a base.
    (tmp_path / "m0.sl").write_text(
        """export class Box[U]:
    pub l: list[U] = []
    pub fn add(self, v: U) -> int32:
        self.l.append(v)
        return int32(len(self.l))
"""
    )
    (tmp_path / "m1.sl").write_text(
        """from m0 import Box as Base
export class Item[U](Base[list[U]]):
    pub n: int32 = 1
export class Box[U](Item[list[U]]):
    pub m: int32 = 2
"""
    )
    run_with_asan(
        tmp_path,
        """from m0 import Box
from m1 import Box as Deep
fn main() -> None:
    print(Deep[int32]().add([[1]]))
    print(Box[int32]().add(1))
""",
        "1\n1\n",
    )
