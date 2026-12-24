"""Equality of tuples, records, classes, options, and collections that own managed values."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


# Coverage: docs/examples/02-intermediate/08-collections.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_tuples_compare_element_by_element(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Point:
    x: int32
    name: string

fn pair(n: int32) -> tuple[int32, string]:
    return (n, `p{n}`)

fn same[T](left: T, right: T) -> bool:
    return left == right

fn main() -> None:
    let a = (1, `x{1}`)
    let b = (1, 'x1')
    print(a == b)
    print(a != b)
    print((2, `x{1}`) != a)
    print(pair(1) == (1, 'p1'))
    print(pair(2) != pair(2))
    let xs = [1, 2]
    let c = (xs, Point { x: 1, name: `n` }, (1, `in`))
    print(c == ([1, 2], Point { x: 1, name: 'n' }, (1, 'in')))
    print(c != ([1], Point { x: 1, name: 'n' }, (1, 'in')))
    print((1.5, 2) == (1.5, 2))
    let v: tuple[int32, ...] = (1, 2, 3)
    let w: tuple[int32, ...] = (1, 2)
    print(v == w)
    print(same((1, `s`), (1, 's')))
    for i in 0..2:
        print(pair(i) == (i, `p{i}`))
""",
        "true\nfalse\ntrue\ntrue\nfalse\ntrue\ntrue\ntrue\nfalse\ntrue\ntrue\ntrue\n",
    )


def test_record_class_and_option_results_release_after_comparison(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Point:
    x: int32
    name: string

class Counter:
    count: int32

    fn new(count: int32):
        self.count = count

fn point(n: int32) -> Point:
    return Point { x: n, name: `p{n}` }

fn tag(n: int32) -> Option[string]:
    return `t{n}`

fn main() -> None:
    let q = point(1)
    print(point(1) == q)
    print(q == Point { x: 1, name: `p{1}` })
    print(Point { x: 1, name: 'p1' } != point(1))
    let c = Counter(1)
    print(Counter(1) == c)
    print(c == c)
    print(tag(1) == tag(1))
""",
        "true\ntrue\nfalse\nfalse\ntrue\ntrue\n",
    )


def test_collections_compare_by_content(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Point:
    x: int32
    name: string

fn digits() -> list[int32]:
    return [1, 2, 3]

fn same[T](left: T, right: T) -> bool:
    return left == right

fn main() -> None:
    print([1, 2] == [1, 2])
    let a: list[int32] = [1, 2]
    let b: list[int32] = [1, 2]
    print(a == b)
    print(a != b)
    print(a is b)
    print(a == [2, 1])
    print(a == [1, 2, 3])
    print(digits() == digits())
    let nested: list[list[string]] = [[`a{1}`], ['b']]
    print(nested == [['a1'], ['b']])
    print(nested != [['a1'], ['c']])
    let points: list[Point] = [Point { x: 1, name: `p{1}` }]
    print(points == [Point { x: 1, name: 'p1' }])
    let zero: float64 = 0.0
    let nan: list[float64] = [zero / zero]
    print(nan == nan)
    let some: list[Option[int32]] = [1, None]
    let other: list[Option[int32]] = [None, 1]
    print(some == other)
    print({1, 2, 3} == {3, 2, 1})
    print({`a{1}`} != {'a2'})
    print({'a': 1, 'b': 2} == {'b': 2, 'a': 1})
    print({'a': 1} == {'a': 2})
    print({'a': 1} == {'b': 1})
    let groups: map[string, list[int32]] = {`k{1}`: [1]}
    print(groups == {'k1': [1]})
    let fixed: array[int32, 3] = ![1, 2, 3]
    let copy: array[int32, 3] = ![1, 2, 3]
    print(fixed == copy)
    print(fixed is copy)
    print(same([`s{1}`], ['s1']))
    assert_eq([[1], [2]], [[1], [2]])
    assert_ne({'a': [1]}, {'a': [2]})
""",
        "true\ntrue\nfalse\nfalse\nfalse\nfalse\ntrue\ntrue\ntrue\ntrue\nfalse\nfalse\n"
        "true\ntrue\ntrue\nfalse\nfalse\ntrue\ntrue\nfalse\ntrue\n",
    )


# Coverage: docs/examples/03-advanced/16-protocols.sl
def test_protocol_values_compare_record_content_and_class_identity(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Named:
    name: string

record Person:
    name: string
    age: int32

record Pet:
    name: string

class User:
    name: string = ''
    fn new(name: string) -> User:
        self.name := name
        return self

fn main() -> None:
    let a: Named = Person { name: `Ana`, age: 30 }
    let b: Named = Person { name: 'Ana', age: 30 }
    let c: Named = Person { name: 'Ana', age: 31 }
    let d: Named = Pet { name: 'Ana' }
    print(a == b)
    print(a == c)
    print(a == d)
    print(a != d)
    let user = User(`Bo`)
    let e: Named = user
    let f: Named = user
    let g: Named = User('Bo')
    print(e == f)
    print(e == g)
    print(e == a)
    let items: list[Named] = [a, e]
    print(b in items)
    print(g in items)
    let unique: set[Named] = {a, b, c, d}
    print(len(unique))
""",
        "true\nfalse\nfalse\ntrue\ntrue\nfalse\nfalse\ntrue\nfalse\n3\n",
    )


# Coverage: docs/examples/03-advanced/16-protocols.sl
def test_protocol_values_of_different_classes_and_nested_records(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Person:
    name: string
    age: int32

record Pet:
    name: string

class User:
    name: string = 'x'

protocol Named:
    name: string

class Dog:
    name: string = 'd'
    weight: float64 = 2.5

record Nan:
    name: string
    v: float64

record Many:
    name: string
    tags: list[string]
    inner: Pet

fn main() -> None:
    let u: Named = User()
    let d: Named = Dog()
    print(u == d)
    print(d == u)
    let s: set[Named] = {u, d, u}
    print(len(s))
    let z: float64 = 0.0
    let n: float64 = z / z
    let a: { name: string, ... } = Nan { name: 'n', v: n }
    let b: { name: string, ... } = Nan { name: 'n', v: n }
    print(a == b)
    print(a == a)
    let m1: Named = Many { name: 'm', tags: ['x'], inner: Pet { name: 'p' } }
    let m2: Named = Many { name: 'm', tags: ['x'], inner: Pet { name: 'p' } }
    let m3: Named = Many { name: 'm', tags: ['y'], inner: Pet { name: 'p' } }
    print(m1 == m2)
    print(m1 == m3)
    let ms: set[Named] = {m1, m2, m3}
    print(len(ms))
    let mp: map[Named, int32] = {m1: 1, m2: 2}
    print(len(mp))
""",
        "false\nfalse\n2\nfalse\nfalse\ntrue\nfalse\n2\n1\n",
    )


# Coverage: docs/examples/03-advanced/16-protocols.sl
def test_protocol_and_row_membership_box_record_and_class_needles(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Named:
    name: string

record Pet:
    name: string
    tags: list[string]

record Box[T]:
    name: string
    item: T

class User:
    name: string = 'u'

fn pet(name: string) -> Pet:
    return Pet { name: name, tags: [name] }

fn has[T: Named](x: T, items: list[Named]) -> bool:
    return x in items

fn main() -> None:
    let p = pet('a')
    let user = User()
    let n: Named = p
    let r: { name: string, ... } = p
    let ns: list[Named] = [n, user]
    let rs: list[{ name: string, ... }] = [r]
    let ss: set[Named] = {n}
    let ms: map[Named, int32] = {n: 1}
    print(ns.contains(n))
    print(rs.contains(r))
    print(ss.contains(pet('a')))
    print(Pet { name: 'a', tags: ['a'] } in ss)
    print(p in ns)
    print(pet('b') in ns)
    print(pet('a') not in rs)
    print(user in ns)
    print(User() in ns)
    print(p in ms)
    print(Box[int32] { name: 'x', item: 1 } in ns)
    let hits = 0
    for name in ['a', 'b', 'a']:
        if pet(name) in ss:
            hits += 1
    print(hits)
    print(has(pet('a'), ns))
    print(has(User(), ns))
""",
        "true\ntrue\ntrue\ntrue\ntrue\nfalse\nfalse\ntrue\nfalse\ntrue\nfalse\n2\ntrue\nfalse\n",
    )


def test_functions_compare_their_code_and_captured_values(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn same[T](a: T, b: T) -> bool:
    return a == b
fn f(x: int32) -> int32:
    return x
class Box[T]:
    pub v: T
    pub fn new(v: T):
        self.v = v
    pub fn same(self, other: Box[T]) -> bool:
        return self.v == other.v
    pub fn differs(self, other: Box[T]) -> bool:
        return self.v != other.v
fn main() -> None:
    let k = 3
    let name = `k{k}`
    let h = lambda x: int32 => x + k
    let g = h
    print(h == g)
    print(h != g)
    print(same(f, f))
    print(same(h, h))
    let b = Box(lambda x: int32 => `{name}{x}`)
    let c = Box(lambda x: int32 => `{name}{x}`)
    print(b.same(b))
    print(b.differs(b))
    print((lambda x: int32 => `{name}{x}`) == (lambda x: int32 => `{name}`))
""",
        "true\nfalse\ntrue\ntrue\ntrue\nfalse\nfalse\n",
    )
