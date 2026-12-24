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


def test_plain_values_decide_the_type_of_an_option(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record R[T]:
    a: list[T]
    b: Option[T]
record D[T]:
    b: Option[T]
    c: map[string, Option[T]]
fn first[T](a: T, b: Option[T]) -> T:
    return b ?? a
fn map_[T, U](b: Option[T], f: Callable[T, U]) -> U:
    return f(b ?? unreachable_[T]())
fn unreachable_[T]() -> T:
    let xs: list[T] = []
    return xs.get(0)
fn f[T](a: list[Option[T]]) -> int64:
    return a.len()
fn both[T](a: Option[T], b: Option[T]) -> int32:
    return a is None ? 0 : b is None ? 1 : 2
fn tup[T](a: tuple[int32, Option[T]]) -> bool:
    let (_, b) = a
    return b is None
class B[T]:
    pub b: Option[T]
    fn new(b: Option[T]):
        self.b = b
    pub fn other[U](u: Option[U], f: Callable[T, U, U]) -> Option[U]:
        return u
fn main() -> None:
    let v = `v{1}`
    let r = R { a: [], b: v }
    let ra = r.a
    print(r.a)
    print(D { b: None, c: {'a': `x{2}`} }.b ?? 'none')
    print(first([`a{1}`], []))
    print(map_(5, lambda x => x + 1))
    print(map_(`s{1}`, lambda x => [x]))
    print(f([`q{1}`, None]))
    print(both(5, None))
    print(both(None, `k{1}`))
    print(both(`k{1}`, `j{1}`))
    print(tup((1, `t{1}`)))
    let b = B([`c{1}`])
    print(b.b ?? [])
    print(b.other(4, lambda x, y => y) ?? 0)
    print(both([], [1]))
    print(both(...(5, 6)))
""",
        "[]\nnone\n[]\n6\n[s1]\n2\n1\n0\n2\nfalse\n[c1]\n4\n2\n2\n",
    )


def test_a_class_infers_type_arguments_that_are_type_parameters(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Box[T]:
    pub item: T
    fn new(item: T):
        self.item = item
    pub fn swap[U](self, other: U) -> string:
        let pair = Pair(other, self.item)
        return `{pair.left} {pair.right}`
    pub fn hidden[T](self, other: T) -> T:
        return Box(other).item
class Pair[A, B]:
    pub left: A
    pub right: B
    fn new(left: A, right: B):
        self.left = left
        self.right = right
    pub fn swap(self) -> Pair[B, A]:
        return Pair(self.right, self.left)
fn show[T](box: Box[T]) -> T:
    return box.item
fn wrap[T](value: T) -> string:
    let nested = Box(Box([value, value]))
    return `{nested.item.item} {show(Box(value))}`
fn main() -> None:
    print(wrap(1))
    print(wrap(`a{1}`))
    print(show(Box(`b{1}`)))
    print(Box(`c{1}`).swap(2))
    print(Box(1).hidden(`d{1}`))
    print(Pair(`e{1}`, 3).swap().right)
    fn inner[V](value: V) -> V:
        return Box(value).item
    print(inner(`f{1}`))
""",
        "[1, 1] 1\n[a1, a1] a1\nb1\n2 c1\nd1\ne1\nf1\n",
    )


def test_a_new_result_gives_a_type_parameter_its_payload(tmp_path: Path) -> None:
    source = """effect Step:
    fn next() -> None:
        ...
fn first[T, X](r: Result[T, X], other: T) -> T:
    return match r:
        Ok(v) => v
        Err(_) => other
fn swap[T, X](other: T, r: Result[T, X]) -> T:
    return first(r, other)
fn keep[T, X](r: Result[T, X], e: X) -> Result[T, X]:
    return r
fn failed[T](r: Result[string, T], other: T) -> T:
    return match r:
        Ok(_) => other
        Err(e) => e
fn both[T](r: Result[T, string], other: T) -> T:
    return first(r, other)
fn many[T](rs: list[Result[T, string]], other: T) -> int64:
    return len(rs)
class Box[T]:
    pub r: Result[T, string]
    fn new(self, r: Result[T, string]) -> None:
        self.r = r
record Held[T]:
    r: Result[T, string]
fn asked(s: string) -> list[string] & {Step}:
    let r = both(Ok([s]), ['b'])
    perform Step.next()
    return both(keep(Ok([s]), 'e'), r)
fn wide() -> Result[list[int64], string]:
    return keep(Ok([1]), 'e')
fn main() -> None:
    print(both(Ok(1), 2))
    print(both(Ok([1]), [2]))
    print(both(Ok([]), [2]))
    print(both(Err('x'), [2]))
    print(both(other=2, r=Ok(1)))
    print(first[list[int32], string](Ok([1]), [2]))
    print(keep(Ok((1, 'a')), 'e'))
    print(failed(Err([1]), [2]))
    print(many([Ok([1]), Err('a')], [3]))
    let s = 'q'
    print(keep(s == 'q' ? Ok([1]) : Err('k'), 'e'))
    print(wide())
    print(Box(Ok([1])).r)
    print(Held { r: Ok([1]) }.r)
    print(handle asked('q'):
        effect Step.next():
            let once = resume None
            return resume None
    )
"""
    expected = """1
[1]
[]
[2]
1
[1]
Ok((1, a))
[1]
2
Ok([1])
Ok([1])
Ok([1])
Ok([1])
[q]
"""
    run_with_asan(tmp_path, source, expected)
