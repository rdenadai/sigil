"""Calls with `super` and overrides that analysis rejects."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            """class A:
    fn g[V, W](self, v: V, w: W) -> V:
        return v
class B(A):
    override fn g[W, V](self, v: V, w: W) -> V:
        return v
fn main() -> None:
    print(1)
""",
            "Override 'g' has incompatible signature",
        ),
        (
            """protocol Show:
    fn show(self) -> string
class A:
    pub fn f[V: Show](self, v: V) -> string:
        return v.show()
class B(A):
    pub override fn f[Q](self, v: Q) -> string:
        return ''
fn main() -> None:
    print(1)
""",
            "Override 'f' has incompatible signature",
        ),
    ],
)
def test_override_type_parameters_match_by_position(parse, source: str, message: str) -> None:
    # docs/examples/03-advanced/20-generics.sl
    with pytest.raises((SemanticError, ExceptionGroup)) as raised:
        SemanticAnalyzer(parse(source)).analyze()
    errors = getattr(raised.value, "exceptions", (raised.value,))
    assert any(message in str(error) for error in errors)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            """abstract class S:
    fn w[V](self, v: V) -> int32:
        pass
    fn n(self) -> int32:
        pass
class C(S):
    override fn w[V](self, v: V) -> int32:
        return super.w(v)
    override fn n(self) -> int32:
        return super.n()
fn main() -> None:
    print(C().n())
""",
            "super method 'w' is abstract in 'S'",
        ),
        (
            """class A:
    static fn s(n: int32 = 3) -> int32:
        return n
class B(A):
    fn go(self) -> int32:
        return super.s()
fn main() -> None:
    print(B().go())
""",
            "Static method 's' must be called on its class",
        ),
        (
            """class A:
    pub n: int32 = 1
    fn new(n: int32 = 2):
        self.n := n
class B(A):
    fn go(self) -> None:
        let a = super.new(4)
fn main() -> None:
    B().go()
""",
            "Constructor 'new' must be called on its class",
        ),
        (
            """abstract class R:
    pub fn f[V](self, v: V) -> string:
        return 'r'
class A(R):
    pub override fn f[V](self, v: V) -> string:
        return `a {super.f([v])}`
abstract class X(R):
    pub override fn f[V](self, v: V) -> string:
        pass
class D(A, X):
    pub d: int32 = 1
fn main() -> None:
    print(D().f(1))
""",
            "'super.f' of a base calls the abstract method of base 'X'",
        ),
        (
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
    pub d: int32 = 1
fn main() -> None:
    print(D().f())
""",
            "'super.f' of a base calls the abstract method of base 'X'",
        ),
    ],
)
def test_super_needs_a_method_with_a_body(parse, source: str, message: str) -> None:
    # docs/examples/02-intermediate/11d-c3-next-method-resolution.sl
    with pytest.raises((SemanticError, ExceptionGroup)) as raised:
        SemanticAnalyzer(parse(source)).analyze()
    errors = getattr(raised.value, "exceptions", (raised.value,))
    assert any(message in str(error) for error in errors)
