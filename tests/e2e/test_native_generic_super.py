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
