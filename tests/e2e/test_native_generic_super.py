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


def test_effectful_constructor_of_a_generic_base(tmp_path):
    # docs/examples/04-expert/20-effects.sl: a subclass runs the constructor of a generic base that performs.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask(q: string) -> int32:
        ...
class Box[T]:
    pub v: T
    fn new(v: T) -> Self & {Ask}:
        self.v = v
        let n = perform Ask.ask('q')
class Mid(Box[string]):
    fn new() -> Self & {Ask}:
        super('x')
class Gen[U](Box[list[U]]):
    pub u: U
    fn new(u: U) -> Self & {Ask}:
        super([u])
        self.u = u
class Low[A](Gen[A]):
    fn new(a: A) -> Self & {Ask}:
        super(a)
fn go() -> string & {Ask}:
    let b = Mid()
    return b.v
fn two() -> list[int32] & {Ask}:
    let b = Gen[int32](4)
    return b.v
fn three[Z](z: Z) -> list[Z] & {Ask}:
    let b = Low[Z](z)
    return b.v
fn main() -> None:
    let r = handle go():
        effect Ask.ask(q) => resume 1
    print(r)
    let s = handle two():
        effect Ask.ask(q) => resume 1
    print(s)
    let t = handle three(`l{1}`):
        effect Ask.ask(q) => resume 1
    print(t)
""",
        "x\n[4]\n[l1]\n",
    )


def test_effectful_constructors_of_several_generic_bases(tmp_path):
    # docs/examples/04-expert/20-effects.sl: each constructor has its own type arguments and defaults.
    (tmp_path / "m.sl").write_text(
        """effect Ask:
    fn ask() -> int32:
        ...

export Ask
export class Base[T, U]:
    pub t: list[T]
    pub u: Option[U]
    pub n: int32 = 1
    fn new(t: list[T], u: Option[U] = None, k: int32 = 7) -> Self & {Ask}:
        let more: list[T] = [...t, ...t]
        let a = perform Ask.ask()
        self.t = more
        self.u = u
        self.n := a + k
    pub fn size(self) -> int32:
        return int32(len(self.t)) + self.n
export class Mid[V](Base[list[V], V]):
    pub v: V
    fn new(v: V, k: int32 = 100) -> Self & {Ask}:
        super([[v]], v)
        let b = perform Ask.ask()
        self.v = v
        self.n := self.n + b + k
"""
    )
    run_with_asan(
        tmp_path,
        """from m import Ask, Base, Mid
class T(Mid[string]):
    pub z: string
    fn new(z: string, k: int32 = 1000) -> Self & {Ask}:
        super(`<{z}>`)
        self.z = z
class Low[T](Mid[list[T]]):
    pub w: T
    fn new(w: T) -> Self & {Ask}:
        super([w], 5)
        let q = perform Ask.ask()
        self.w = w
        self.n := self.n + q
fn main() -> None:
    let t = handle T('x'):
        effect Ask.ask() => resume 2
    print(t.t)
    print(t.u ?? '')
    print(t.n)
    print(t.size())
    let l = handle Low[int32](4):
        effect Ask.ask() => resume 3
    print(l.t)
    print(l.n)
    let b: Base[list[list[int32]], list[int32]] = l
    print(b.size())
""",
        "[[<x>], [<x>]]\n<x>\n111\n113\n[[[4]], [[4]]]\n21\n23\n",
    )


def test_effectful_constructor_shares_a_type_parameter_name(tmp_path):
    # docs/examples/04-expert/20-effects.sl: both classes call their type parameter `T`.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> int32:
        ...
class Base[T]:
    pub t: list[T]
    fn new(t: list[T]) -> Self & {Ask}:
        let more: list[T] = [...t, ...t]
        let a = perform Ask.ask()
        self.t = more
class Low[T](Base[list[T]]):
    fn new(w: T) -> Self & {Ask}:
        super([[w]])
fn main() -> None:
    let l = handle Low[int32](4):
        effect Ask.ask() => resume 3
    print(l.t)
""",
        "[[4], [4]]\n",
    )


def test_effectful_defaults_share_a_type_parameter_name(tmp_path):
    # docs/examples/04-expert/20-effects.sl: caller and callee call their type parameter `T`.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> int32:
        ...
fn g[T](v: T, l: list[T] = [], m: list[list[T]] = [[...l]]) -> int32 & {Ask}:
    let a = perform Ask.ask()
    return a + int32(len(l) + len(m))
class A[T]:
    pub t: Option[T]
    pub fn d(self, v: T, m: list[list[T]] = [[], []]) -> int32 & {Ask}:
        let a = perform Ask.ask()
        return a + int32(len(m))
fn f[T](v: T) -> int32 & {Ask}:
    let a = A[list[T]]()
    let x = a.d([v])
    let y = g([v])
    return x + y
fn main() -> None:
    let l = handle f(4):
        effect Ask.ask() => resume 3
    print(l)
""",
        "9\n",
    )


def test_override_renames_its_type_parameters(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: type parameters of an override match by position.
    run_with_asan(
        tmp_path,
        """class A:
    fn g[V, W](self, v: V, w: W) -> tuple[V, list[W]]:
        return (v, [w])
class B(A):
    override fn g[W, V](self, v: W, w: V) -> tuple[W, list[V]]:
        return super.g(v, w)
class C[T](A):
    override fn g[X, Y](self, v: X, w: Y) -> tuple[X, list[Y]]:
        return (v, [w, w])
fn main() -> None:
    let a: A = B()
    let (x, y) = a.g(1, 'k')
    print(x)
    print(y)
    let c: A = C[int32]()
    let (p, q) = c.g('p', 2)
    print(p)
    print(q)
""",
        "1\n[k]\np\n[2, 2]\n",
    )


def test_method_and_class_share_a_type_parameter_name(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: a type argument of the base has the name of a type parameter of the method.
    run_with_asan(
        tmp_path,
        """class A[T]:
    pub t: T
    fn new(t: T):
        self.t = t
    fn f[V](self, v: V) -> tuple[T, V]:
        return (self.t, v)
    fn id[W](self, w: W) -> W:
        return w
class B[V](A[list[V]]):
    fn new(v: V):
        super([v])
    fn go(self, v: V) -> tuple[list[V], int32]:
        return self.f(1)
    fn go2(self, v: V) -> tuple[list[V], V]:
        return self.f(v)
    override fn f[W](self, v: W) -> tuple[list[V], W]:
        return super.f(self.id(v))
class C[V](A[V]):
    fn new(v: V):
        super(v)
    override fn f[X](self, v: X) -> tuple[V, X]:
        return super.f(v)
    fn go(self) -> tuple[V, list[V]]:
        return super.f([self.t])
fn main() -> None:
    let b = B[string]('q')
    print(b.go('r'))
    print(b.go2('r'))
    print(C[int32](3).go())
    print(C[int32](3).f('k'))
""",
        "([q], 1)\n([q], r)\n(3, [3])\n(3, k)\n",
    )


def test_override_renames_a_bounded_type_parameter(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: the bounds must still be the same.
    run_with_asan(
        tmp_path,
        """protocol Show:
    fn show(self) -> string
class S:
    pub fn show(self) -> string:
        return 's'
class A:
    pub fn f[V: Show](self, v: V) -> string:
        return v.show()
class B(A):
    pub override fn f[Q: Show](self, v: Q) -> string:
        return `{super.f(v)}{v.show()}`
fn main() -> None:
    print(B().f(S()))
""",
        "ss\n",
    )


def test_defaults_of_generic_super_calls(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: a call without an argument uses the default of the method that it reaches.
    run_with_asan(
        tmp_path,
        """class A[T]:
    pub t: T
    pub k: int32 = 0
    fn new(t: T, l: list[T] = [], k: int32 = 3):
        self.t = t
        self.k := k + int32(len(l))
    pub fn d[W](self, w: W, l: list[W] = [], m: list[T] = [], k: int32 = 5) -> int32:
        return k + int32(len(l) + len(m))
class B[X](A[list[X]]):
    fn new(x: X, k: int32 = 50):
        super(...([x], [[x], [x]]))
    pub override fn d[Z](self, w: Z, l: list[Z] = [], m: list[list[X]] = [], k: int32 = 500) -> int32:
        return super.d(w) + super.d([w], [[w]]) + super.d(w, k=k)
fn main() -> None:
    print(B('q').k)
    print(B('q').d(1))
    let a: A[list[string]] = B('q')
    print(a.d(1, k=1))
""",
        "5\n511\n12\n",
    )


def test_unreached_super_of_an_abstract_method(tmp_path):
    # docs/examples/02-intermediate/11d-c3-next-method-resolution.sl: an override without `super` ends the chain.
    run_with_asan(
        tmp_path,
        """abstract class R:
    pub fn f(self) -> string:
        return 'r'
class A(R):
    pub override fn f(self) -> string:
        return `a {super.f()}`
abstract class X(R):
    pub override fn f(self) -> string:
        pass
class D(A, X):
    pub override fn f(self) -> string:
        return 'd'
class E(X, A):
    pub override fn f(self) -> string:
        return 'e'
fn main() -> None:
    print(D().f())
    print(E().f())
""",
        "d\ne\n",
    )


def test_inherited_field_of_a_generic_base_is_assigned(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: the field has the type arguments of the base.
    run_with_asan(
        tmp_path,
        """class A[T]:
    pub a: list[T] = []
    pub o: Option[T]
class B(A[int32]):
    pub b: int32 = 1
class C[X](A[list[X]]):
    pub c: int32 = 1
    fn put(self, x: X) -> None:
        self.a := [[x]]
        self.o := [x]
fn main() -> None:
    let b = B()
    b.a := [3]
    b.o := 4
    b.a := [...b.a, 5]
    print(b.a)
    print(b.o ?? 0)
    let c = C[string]()
    c.put('q')
    print(c.a)
    print(c.o ?? [])
    c.a := []
    print(c.a)
""",
        "[3, 5]\n4\n[[q]]\n[q]\n[]\n",
    )


def test_inherited_field_of_a_generic_base_in_patterns_and_junctions(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: patterns and junction writes read the same type.
    run_with_asan(
        tmp_path,
        """class A[T]:
    pub a: list[T] = []
class B(A[int32]):
    pub b: int32 = 1
fn f(l: list[int32]) -> list[int32]:
    return l
fn main() -> None:
    let b = B()
    b.a := [3]
    let r = match b:
        B { a: x, b: y } => f(x)
        _ => f([1])
    print(r)
    let j: all[B] = all(B(), B())
    j.a := [7]
    print(b.a)
""",
        "[3]\n[3]\n",
    )


def test_junction_field_write_in_a_generic_function(tmp_path):
    # docs/examples/03-advanced/18-junctions.sl: the members have the type arguments of the call.
    run_with_asan(
        tmp_path,
        """class A[T]:
    pub n: int32 = 1
    pub l: list[T] = []
fn f[T](v: T) -> int32:
    let j: all[A[T]] = all(A[T](), A[T]())
    j.n := 4
    print(j.n)
    return 1
fn main() -> None:
    print(f('a'))
""",
        "all(4, 4)\n1\n",
    )


def test_super_of_an_effectful_method_of_a_generic_base(tmp_path):
    # docs/examples/04-expert/20-effects.sl: the result has the type arguments of the base.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> int32:
        ...
class A[T]:
    pub t: T
    fn new(t: T):
        self.t = t
    fn f(self) -> T & {Ask}:
        let n = perform Ask.ask()
        return self.t
class B(A[string]):
    fn new():
        super('b')
    override fn f(self) -> string & {Ask}:
        let s = super.f()
        let n = perform Ask.ask()
        return `{s}{n}`
class C[X](A[list[X]]):
    fn new(x: X):
        super([x])
    override fn f(self) -> list[X] & {Ask}:
        return super.f()
fn go(a: A[string]) -> string & {Ask}:
    return a.f()
fn main() -> None:
    let r = handle go(B()):
        effect Ask.ask() => resume 2
    print(r)
    let c = C[int32](5)
    let s = handle c.f():
        effect Ask.ask() => resume 2
    print(s)
""",
        "b2\n[5]\n",
    )


def test_optional_constructor_parameters_of_one_name(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: each level keeps the default that `super` leaves out.
    run_with_asan(
        tmp_path,
        """class A[T]:
    pub a: int32 = 0
    pub t: Option[T]
    fn new(z: int32 = 1, l: list[T] = []):
        self.a := z + int32(len(l))
class B[T](A[list[T]]):
    pub b: int32 = 0
    fn new(z: int32 = 10):
        super()
        self.b := z
class C(B[int32]):
    pub c: int32 = 0
    fn new(z: int32 = 100):
        super(z + 1)
        self.c := z
class D(C):
    pub d: int32 = 0
    fn new(z: int32 = 1000):
        self.d := z
fn main() -> None:
    let b = B[string](5)
    print((b.a, b.b))
    let c = C()
    print((c.a, c.b, c.c))
    let d = D()
    print((d.a, d.b, d.c, d.d))
""",
        "(1, 5)\n(1, 101, 100)\n(1, 101, 100, 1000)\n",
    )


def test_effectful_constructors_leave_out_generic_defaults(tmp_path):
    # docs/examples/04-expert/20-effects.sl: a default has the type arguments of its base.
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> int32:
        ...
class A[T]:
    pub a: int32 = 0
    pub t: list[T] = []
    fn new(z: int32 = 1, l: list[T] = [], m: list[list[T]] = [[...l]]) -> Self & {Ask}:
        let q = perform Ask.ask()
        self.a := z + q + int32(len(l) + len(m))
        self.t := [...l, ...l]
class B[T](A[list[T]]):
    pub b: int32 = 0
    fn new(v: T, z: int32 = 10) -> Self & {Ask}:
        super(l=[[v]])
        self.b := z
class C[T](B[list[T]]):
    pub c: int32 = 0
    fn new(v: T, z: int32 = 100) -> Self & {Ask}:
        super([v], 5)
        self.c := z
class D[T](A[list[T]]):
    fn new() -> Self & {Ask}:
        super()
fn main() -> None:
    let c = handle C('x'):
        effect Ask.ask() => resume 2
    print((c.a, c.b, c.c))
    print(c.t)
    let d = handle D[string]():
        effect Ask.ask() => resume 2
    print((d.a, d.t))
""",
        "(5, 5, 100)\n[[[x]], [[x]]]\n(4, [])\n",
    )


def test_lambda_body_decides_a_type_parameter(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: only the body of the lambda tells the type argument.
    run_with_asan(
        tmp_path,
        """fn conv[U](v: int32, f: Callable[int32, U]) -> list[U]:
    return [f(v)]
class A[T]:
    pub t: T
    fn new(t: T):
        self.t = t
    fn m[U](self, f: Callable[T, U]) -> U:
        return f(self.t)
    fn go(self) -> string:
        return self.m(lambda x => 'z')
fn main() -> None:
    print(conv(4, lambda x: int32 => `m{x}`))
    print(conv(4, lambda x => `m{x}`))
    print(A(1).m(lambda x => `k{x}`))
    print(A(1).go())
""",
        "[m4]\n[m4]\nk1\nz\n",
    )


def test_lambda_body_decides_a_part_of_a_type(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: the type parameter is a part of the result, or has another argument.
    run_with_asan(
        tmp_path,
        """fn each[T, U](l: list[T], f: Callable[T, U]) -> list[U]:
    let r: list[U] = []
    for x in l:
        r.append(f(x))
    return r
fn wrap[U](f: Callable[int32, list[U]]) -> list[U]:
    return f(1)
fn both[U](f: Callable[int32, U], u: U) -> list[U]:
    return [u, f(1)]
fn out[T](v: T) -> list[T]:
    return each([v], lambda x => x)
fn main() -> None:
    print(each([1, 2], lambda x => `a{x}`))
    print(each(['q'], lambda x => 1.5))
    print(wrap(lambda x => [x, 2]))
    print(both(lambda x => 7, 8))
    print(out(true))
""",
        "[a1, a2]\n[1.5]\n[1, 2]\n[8, 7]\n[true]\n",
    )


def test_method_calls_infer_like_function_calls(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: arguments of a generic method see its parameter types.
    run_with_asan(
        tmp_path,
        """class N[T]:
    pub t: Option[T]
    pub fn fold[A](self, a: A, f: Callable[A, A]) -> A:
        return f(a)
    pub fn j[A](self, a: list[A], b: list[A]) -> list[A]:
        return [...a, ...b]
    pub fn each[A, B](self, l: list[A], f: Callable[A, B]) -> list[B]:
        let r: list[B] = []
        for x in l:
            r.append(f(x))
        return r
    pub fn own[T2](self, t: list[T], v: T2) -> list[T]:
        return self.j(t, [])
class M(N[string]):
    pub override fn j[Z](self, a: list[Z], b: list[Z]) -> list[Z]:
        return super.j(super.each(a, lambda q => q), [])
fn over[A](v: A) -> list[A]:
    let n = N[list[A]]()
    return n.each([n.fold([v], lambda q => [...q, ...q])], lambda q => v)
fn main() -> None:
    let n = N[int32]()
    print(n.fold(1, lambda q => q + 1))
    print(n.fold[int32](1, lambda q => q + 1))
    print(n.fold(f=lambda q => q + 1, a=4))
    print(n.j([1], []))
    print(n.j([], [2]))
    print(n.own([], 'k'))
    print(n.each([1, 2], lambda q => `s{q}`))
    print(M().j(['a'], []))
    print(over(true))
""",
        "2\n2\n5\n[1]\n[2]\n[]\n[s1, s2]\n[a]\n[true]\n",
    )


def test_imported_method_completes_an_abstract_generic_method(tmp_path):
    # docs/examples/02-intermediate/11c-generic-abstract-classes.sl: the body is in another module than the class that fills the slot.
    (tmp_path / "m0.sl").write_text(
        """export class Root:
    pub n: int32 = 1
    pub fn two[W](self, w: W) -> string:
        return 'root'
"""
    )
    run_with_asan(
        tmp_path,
        """from m0 import Root
abstract class Item[V]:
    pub i: int32 = 3
    pub fn two[W](self, w: W) -> string:
        pass
    pub fn call[W](self, w: W) -> string:
        return self.two(w)
class Cell[V](Root, Item[V]):
    pub c: int32 = 4
class Plain(Root, Item[string]):
    pub c: int32 = 4
fn main() -> None:
    let c = Cell[int32]()
    print(c.call(1))
    let i: Item[int32] = c
    print(i.two('x'))
    print(Plain().call(true))
""",
        "root\nroot\nroot\n",
    )
