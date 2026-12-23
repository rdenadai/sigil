"""Classes that specialized bodies build, as in docs/examples/03-advanced/20-generics.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_a_generic_function_calls_one_of_another_module(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: `plain.twice[T]` takes the type argument of the caller.
    (tmp_path / "plain.sl").write_text(
        """export fn twice[T](v: T) -> list[T]:
    return [v, v]
"""
    )
    run_with_asan(
        tmp_path,
        """import plain
fn use[T](v: T) -> list[T]:
    return plain.twice[T](v)
fn main() -> None:
    print(use(3))
    print(use(`x{1}`))
""",
        "[3, 3]\n[x1, x1]\n",
    )


def test_a_record_literal_keeps_the_type_parameters_of_its_body_apart(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: both the record and the function name a parameter T.
    run_with_asan(
        tmp_path,
        """record R[T]:
    v: T
    n: Option[T]
fn g[T, U](v: T, u: U) -> tuple[R[list[T]], R[U]]:
    return (R[list[T]] { v: [v], n: [v] }, R[U] { v: u, n: None })
fn main() -> None:
    let t = g(1, `x{1}`)
    let (a, b) = t
    print(a.v)
    print(b.v)
""",
        "[1]\nx1\n",
    )


def test_a_recursive_call_with_a_fixed_deeper_type_ends(tmp_path):
    # docs/examples/03-advanced/20-generics.sl: `deep[list[string]]` calls itself with the same type.
    run_with_asan(
        tmp_path,
        """fn deep[T](v: T, n: int32) -> int32:
    if n == 0:
        return 0
    return 1 + deep[list[string]](['a'], n - 1)
fn main() -> None:
    print(deep(1, 3))
""",
        "3\n",
    )
