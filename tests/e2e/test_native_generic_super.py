"""Generic methods and constructors across a class hierarchy, as in docs/examples/03-advanced/20-generics.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_type_parameters_of_caller_and_callee_share_a_name(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: a call names its own type parameters, whatever the caller has.
    run_with_asan(
        tmp_path,
        """fn a[T](x: T) -> list[T]:
    return [x]
fn b[W](w: W) -> W:
    return w
fn h[V](v: V) -> list[V]:
    return a(b(v))
fn k[T](v: T) -> list[list[T]]:
    return a(a(b(v)))
fn e[T](v: T) -> list[T]:
    let x: list[T] = b([])
    return [...x, ...b([v])]
fn m[T](x: T, l: list[T]) -> int32:
    return int32(len(l))
fn n[T](v: T) -> int32:
    return m(v, []) + m([v], [])
fn main() -> None:
    print(h(1))
    print(k('q'))
    print(e(2))
    print(n(true))
""",
        "[1]\n[[q]]\n[2]\n0\n",
    )


def test_super_calls_a_generic_method(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: an override continues with the method of its base.
    run_with_asan(
        tmp_path,
        """class A:
    pub fn f[V](self, v: V) -> list[V]:
        return [v]
class B(A):
    pub override fn f[V](self, v: V) -> list[V]:
        let one = super.f(v)
        return [...one, ...super.f[V](v)]
fn main() -> None:
    print(B().f[int32](1))
    let a: A = B()
    print(a.f(`x{1}`))
""",
        "[1, 1]\n[x1, x1]\n",
    )


def test_super_takes_other_type_arguments(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: `super` of an override may use other type arguments.
    (tmp_path / "m.sl").write_text(
        """export class A[T]:
    pub t: T
    fn new(t: T):
        self.t = t
    pub fn f[V](self, v: V, k: int32 = cnt([true])) -> tuple[T, V, int32]:
        return (self.t, v, k)
    pub fn g[V](self, v: V) -> string:
        return 'A'
export class B[Q](A[list[Q]]):
    fn new(q: Q):
        super([q])
    pub override fn f[V](self, v: V, k: int32 = 9) -> tuple[list[Q], V, int32]:
        return super.f(v)
    pub override fn g[V](self, v: V) -> string:
        return `{super.g([v])}B`
fn cnt[X](x: list[X]) -> int32:
    return int32(len(x)) + 4
"""
    )
    run_with_asan(
        tmp_path,
        """from m import A, B
class C[T](B[T]):
    fn new(t: T):
        super(t)
class D(C[string]):
    fn new():
        super('d')
    pub override fn g[V](self, v: V) -> string:
        return `{super.g((v, v))}D`
fn main() -> None:
    let a: A[list[string]] = D()
    print(a.f(1))
    print(a.g(2))
""",
        "([d], 1, 5)\nABD\n",
    )


def test_super_of_generic_methods_follows_the_object(tmp_path):
    # docs/examples/02-intermediate/11d-c3-next-method-resolution.sl: the next generic method depends on the class of the object.
    (tmp_path / "m.sl").write_text(
        """export class Root:
    pub r: int32 = 1
    pub fn f[V](self, v: V) -> list[string]:
        return ['root']
export class Left(Root):
    pub l: int32 = 2
    pub override fn f[V](self, v: V) -> list[string]:
        return [...super.f([v]), `left{self.l}`]
export class Right(Root):
    pub x: int32 = 3
    pub override fn f[V](self, v: V) -> list[string]:
        return [...super.f((v, 1)), `right{self.x}`]
"""
    )
    run_with_asan(
        tmp_path,
        """from m import Root, Left, Right
class Both(Left, Right):
    pub b: int32 = 4
class Low(Both):
    pub override fn f[V](self, v: V) -> list[string]:
        return [...super.f(v), 'low']
fn main() -> None:
    let r: Root = Low()
    print(r.f(1))
    print(Both().f('x'))
    print(Left().f(true))
""",
        "[root, right3, left2, low]\n[root, right3, left2]\n[root, left2]\n",
    )


def test_super_calls_an_effectful_generic_method(tmp_path):
    # docs/examples/04-expert/20-effects.sl: a generic method with effects continues with `super`.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> int32:
        ...
class A:
    pub a: int32 = 1
    fn f[V](self, v: V) -> list[V] & {Ask}:
        let n = perform Ask.ask()
        return [v]
class B(A):
    override fn f[V](self, v: V) -> list[V] & {Ask}:
        let l = super.f(v)
        return [...l, v]
fn go(a: A) -> list[string] & {Ask}:
    return a.f('e')
fn main() -> None:
    let r = handle go(B()):
        effect Ask.ask() => resume 1
    print(r)
""",
        "[e, e]\n",
    )


def test_generic_method_calls_an_abstract_generic_method(tmp_path):
    # docs/examples/02-intermediate/11c-generic-abstract-classes.sl: the override gets the type arguments of the call.
    run_with_asan(
        tmp_path,
        """abstract class S:
    fn w[V](self, v: V) -> list[V]:
        pass
    fn two[V](self, v: V) -> list[V]:
        return self.w[V](v)
    fn three[V](self, v: V) -> list[list[V]]:
        return self.w(self.two(v))
class C(S):
    override fn w[V](self, v: V) -> list[V]:
        return [v, v]
class E(C):
    override fn w[V](self, v: V) -> list[V]:
        return [...super.w(v), v]
fn main() -> None:
    let s: S = C()
    print(s.two[string]('z'))
    print(s.three(1))
    let e: S = E()
    print(e.two(true))
""",
        "[z, z]\n[[1, 1], [1, 1]]\n[true, true, true]\n",
    )


def test_generic_class_calls_its_abstract_generic_method(tmp_path):
    # docs/examples/02-intermediate/11c-generic-abstract-classes.sl: the class itself is generic.
    (tmp_path / "m.sl").write_text(
        """export abstract class S[T]:
    pub t: T
    fn new(t: T):
        self.t = t
    pub fn w[V](self, v: V) -> list[V]:
        pass
    pub fn n(self) -> list[T]:
        return self.w(self.t)
"""
    )
    run_with_asan(
        tmp_path,
        """from m import S
class C(S[string]):
    fn new():
        super(`c{1}`)
    pub override fn w[V](self, v: V) -> list[V]:
        return [v, v]
class G[Q](S[list[Q]]):
    fn new(q: Q):
        super([q])
    pub override fn w[V](self, v: V) -> list[V]:
        return [v]
fn use(s: S[string]) -> list[bool]:
    return s.w(true)
fn main() -> None:
    let s: S[string] = C()
    print(s.n())
    print(use(s))
    let g: S[list[int32]] = G[int32](4)
    print(g.n())
""",
        "[c1, c1]\n[true, true]\n[[4]]\n",
    )
