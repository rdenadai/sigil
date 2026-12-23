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


def test_a_method_parameter_hides_the_one_of_its_class(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Box[T]:
    pub value: T
    fn new(value: T):
        self.value = value
    pub fn swap[T](self, other: T) -> T:
        print(self.value)
        return other
    pub fn pair[U](self, a: T, b: U) -> U:
        print(a)
        return b
class Text(Box[string]):
    fn new():
        super(`t{1}`)
    pub override fn swap[V](self, other: V) -> V:
        print('text')
        return other
fn use[U](u: U) -> U:
    let box = Box[U](u)
    return box.pair(u, box.swap(u))
fn main() -> None:
    print(Box[int32](1).swap(`a{1}`))
    let box: Box[string] = Text()
    print(box.swap(3))
    print(use(`z{1}`))
""",
        "1\na1\ntext\n3\nz1\nz1\nz1\n",
    )
