"""Generic calls inside generic bodies at run time (docs/examples/03-advanced/20-generics.sl)."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_inferred_calls_of_functions(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn id[T](v: T) -> T:
    return v
fn two[T](v: T) -> list[T]:
    return [id(v), id(v)]
fn keep[W](w: W, n: int32) -> W:
    if n > 0:
        return keep(id(w), n - 1)
    return w
fn mapped[A, B](v: list[A], f: Callable[A, B]) -> list[B]:
    let out: list[B] = []
    for x in v:
        out.append(f(x))
    return out
fn nest[A](v: A) -> list[list[A]]:
    return mapped([v], lambda x => [x, id(x)])
fn main() -> None:
    print(two(3))
    print(two(`s{1}`))
    print(keep(`k{1}`, 2))
    print(nest(`n{1}`))
""",
        "[3, 3]\n[s1, s1]\nk1\n[[n1, n1]]\n",
    )
