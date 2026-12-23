"""Methods, bases, and defaults of specialized classes, as in docs/examples/03-advanced/20-generics.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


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
