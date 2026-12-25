"""Run `clone` and derived methods from docs/examples/03-advanced/16i-clone-and-derive.sl under ASan."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = E2E_SKIP

P = """
@derive(Stringable, Equatable, Hashable, Comparable, Cloneable)
class P:
    pub x: int32 = 1
    pub name: string = 'p'
    pub tags: list[string] = []

    fn new(self, x: int32, name: string) -> None:
        self.x := x
        self.name := `{name}!`
"""
P = P.replace(", Hashable, Comparable", "")

CASES = {
    "containers": (
        P
        + """
record R:
    tags: list[string]
    n: int32

fn check[T: Cloneable](x: T) -> T:
    return x.clone()

fn main() -> None:
    let p = P(1, 'a')
    let list_of = [p, p]
    let copy = clone(list_of)
    copy.get(0).x := 9
    copy.append(p)
    print(`{list_of.get(0).x} {copy.get(0).x} {copy.get(1).x} {copy.len()}`)
    let nested = {'k': [[p]]}
    let nested_copy = nested.clone()
    nested_copy.get('k', []).get(0).get(0).x := 7
    print(p.x)
    print(nested == nested_copy)
    let row = ![p, p]
    let row_copy = clone(row)
    row_copy.get(0).tags.append('t')
    print(p.tags.len())
    let some: Option[P] = p
    let other = clone(some)
    print(other)
    let nothing: Option[P] = None
    print(clone(nothing))
    let good: Result[P, string] = Ok(p)
    print(clone(good))
    let bad: Result[P, list[string]] = Err(['no'])
    print(clone(bad))
    let either: Union[P, list[string], tuple[int32, string]] = p
    print(clone(either))
    let words: Union[P, list[string], tuple[int32, string]] = ['w']
    print(clone(words))
    let pair: Union[P, list[string], tuple[int32, string]] = (1, `{p.x}`)
    print(clone(pair))
    let r = R { tags: p.tags, n: 1 }
    print(clone(r) == r)
    let kept = clone((p, 'x'))
    print(kept)
    let thawed = clone(r.tags)
    thawed.append('t')
    print(thawed)
    print(check(list_of) == list_of)
    print(check('text'))
    print(check(3))
    let i = 1i
    print(clone(i) == clone(1i))
    let j = clone(i)
    i := 2i
    print(j)
    let imaginary: Option[complex] = 3i
    print(clone(imaginary))
    print(clone({1, 2}))
    print(clone(P(4, 'temporary')))
    print(clone([P(5, 'temporary')]))
    for n in clone(0..2):
        print(n)
""",
        """1 9 1 3
1
false
0
P { x: 1, name: a!, tags: [] }
None
Ok(P { x: 1, name: a!, tags: [] })
Err([no])
P { x: 1, name: a!, tags: [] }
[w]
(1, 1)
true
(P { x: 1, name: a!, tags: [] }, x)
[t]
true
text
3
true
0+1i
0+3i
{1, 2}
P { x: 4, name: temporary!, tags: [] }
[P { x: 5, name: temporary!, tags: [] }]
0
1
""",
    ),
    "drops": (
        """
class Shelf:
    pub items: list[Node] = []

class Node:
    pub shelf: Shelf
    pub name: string

    fn new(self, shelf: Shelf, name: string) -> None:
        self.shelf = shelf
        self.name = name

    pub fn clone(self) -> Node:
        self.shelf.items := []
        return Node(self.shelf, `{self.name}+`)

fn main() -> None:
    let shelf = Shelf()
    shelf.items.append(Node(shelf, `{1}a`))
    shelf.items.append(Node(shelf, `{2}b`))
    let copy = clone(shelf.items)
    print(copy.get(1).name)
    shelf.items := [Node(shelf, `{3}c`)]
    let maybe: Option[Node] = shelf.items.get(0)
    match clone(maybe):
        None => print('none')
        node: Node => print(node.name)
    shelf.items := [Node(shelf, `{4}d`)]
    print(clone(shelf.items.get(0)).name)
    let named = {1: Node(shelf, `{5}e`)}
    print(clone(named).get(1, Node(shelf, 'f')).name)
""",
        "2b+\n3c+\n4d+\n5e+\n",
    ),
    "hierarchy": (
        """
@derive(Stringable, Cloneable, Comparable, Hashable)
class A[T]:
    id: int64
    shared: T

    fn new(self, id: int64, shared: T) -> None:
        self.id = id
        self.shared = shared

@derive(Stringable, Cloneable)
class B(A[string]):
    extra: list[int64] = [1]

    fn new(self, id: int64) -> None:
        super(id, `s{id}`)

    pub fn grow(self) -> None:
        self.extra.append(2)

abstract class Shape:
    pub fn clone(self) -> Shape:
        pass

    pub fn area(self) -> int32:
        pass

@derive(Cloneable)
class Square(Shape):
    side: int32

    fn new(self, side: int32) -> None:
        self.side = side

    pub override fn area(self) -> int32:
        return self.side * self.side

fn main() -> None:
    let b = B(3)
    let copy = b.clone()
    b.grow()
    print(b)
    print(copy)
    let base: A[string] = b
    print(clone(base))
    print(clone([base]))
    print(A(1, 2) < A(1, 3))
    print({A(1, 2), A(1, 2)}.len())
    let shape: Shape = Square(4)
    print(shape.clone().area())
    print(clone([shape]).get(0).area())
""",
        """B { id: 3, shared: s3, extra: [1, 2] }
B { id: 3, shared: s3, extra: [1] }
B { id: 3, shared: s3, extra: [1, 2] }
[B { id: 3, shared: s3, extra: [1, 2] }]
true
1
16
16
""",
    ),
    "tree": (
        """
@derive(Cloneable, Equatable, Stringable)
class Tree:
    pub value: int32
    pub children: list[Tree] = []
    pub next: Option[Tree] = None

    fn new(self, value: int32) -> None:
        self.value = value

fn main() -> None:
    let root = Tree(1)
    root.children.append(Tree(2))
    root.next := Tree(3)
    let copy = clone(root)
    print(copy == root)
    copy.children.get(0).value := 5
    print(copy == root)
    print(root)
""",
        "true\nfalse\nTree { value: 1, children: [Tree { value: 2, children: [], next: None }], "
        "next: Tree { value: 3, children: [], next: None } }\n",
    ),
    "persistent": (
        """
from std.data.collections import PersistentVector, PersistentMap, PersistentSet

@derive(Cloneable, Hashable)
class P:
    pub x: int32 = 1

class Identity:
    pub x: int32 = 1

    pub fn clone(self) -> Identity:
        let made = Identity()
        made.x := self.x
        return made

fn run() -> Result[None, PipelineError]:
    let p = P()
    let numbers = PersistentVector([1, 2])
    print(numbers.clone() == numbers)
    let objects = PersistentVector([p])
    let copy = clone(objects)
    copy.get(0).x := 4
    print(p.x)
    let keyed = PersistentMap({Identity(): [1]})
    let again = clone(keyed)
    for entry in again.iter():
        entry.value.append(entry.key.x)
        print(again.contains(entry.key))
        print(keyed.contains(entry.key))
        print(entry.value.len())
    print(keyed.len())
    let members = PersistentSet({p})
    print(clone(members).contains(P()))
    return Ok(None)

fn main() -> None:
    match run():
        Ok(_) => print('done')
        Err(_) => print('failed')
""",
        "true\n1\ntrue\nfalse\n2\n1\ntrue\ndone\n",
    ),
    "type arguments without the protocols": (
        """
class Plain:
    pub x: int32 = 1

@derive(Equatable, Hashable, Comparable, Cloneable)
class Box[T]:
    pub value: T

    fn new(self, value: T) -> None:
        self.value = value

fn main() -> None:
    let plain = Box(Plain())
    print(plain == plain)
    print(Box([1]) == Box([1]))
    print(Box([1]).clone().value)
    print(Box(3) < Box(4))
    let callback = Box(lambda x: int32 => x + 1)
    let iterator = Box(iter([1]))
    let numbers = Box(0..3)
    let set_of = Box({1})
    let matrix = Box({'a': 1})
    print(clone(matrix).value)
""",
        "true\ntrue\n[1]\ntrue\n{a: 1}\n",
    ),
    "protocols": (
        """
protocol Copied(Cloneable, Stringable):
    fn tag(self) -> string

@derive(Cloneable, Stringable)
class P:
    pub x: list[int32] = [1]

    pub fn tag(self) -> string:
        self.x.append(2)
        return 'p'

record R:
    name: string

@derive(Comparable)
record V:
    major: int32
    name: string

@derive(Comparable)
enum Level:
    Low
    Between { by: V }
    High

fn before(a: Comparable, b: Comparable) -> bool:
    return a.compare(b) < 0

fn smallest[T: Comparable](a: T, b: T) -> T:
    return min(a, b)

fn main() -> None:
    let value: Copied = P()
    let copy = clone(value)
    value.tag()
    print(copy)
    print(value)
    print(clone([value, copy]))
    let boxed: Cloneable = R { name: `r{1}` }
    let same = boxed.clone()
    let many = clone([boxed, same])
    print(many.len())
    let v = V { major: 1, name: `n{1}` }
    let w = V { major: 1, name: `n{2}` }
    print(before(v, w))
    print(smallest(w, v))
    let levels = [Level.High, Level.Between { by: w }, Level.Between { by: v }, Level.Low]
    levels.sort()
    print(levels)
    print(max(Level.Low, Level.High))
    print(smallest(Level.Between { by: w }, Level.High))
    print((1, v) < (1, w))
""",
        """P { x: [1] }
P { x: [1, 2] }
[P { x: [1, 2] }, P { x: [1] }]
2
true
V { major: 1, name: n1 }
[Low, Between { by: V { major: 1, name: n1 } }, Between { by: V { major: 1, name: n2 } }, High]
High
Between { by: V { major: 1, name: n2 } }
true
""",
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_clones_and_derived_methods(name: str, tmp_path: Path) -> None:
    source, output = CASES[name]
    run_with_asan(tmp_path, source, output)


def test_derived_methods_of_another_module(tmp_path: Path) -> None:
    (tmp_path / "shapes.sl").write_text("""@derive(Stringable, Equatable, Hashable, Comparable, Cloneable)
export class Point:
    pub x: int32
    secret: int32 = 3

    pub fn new(x: int32):
        self.x = x

@derive(Stringable, Comparable, Cloneable)
export class Wrap[T]:
    pub value: T

    pub fn new(value: T):
        self.value = value

@derive(Comparable)
export record Day:
    n: int32

export fn twice[T: Cloneable](x: T) -> list[T]:
    return [clone(x), x.clone()]
""")
    source = """from shapes import Point, Wrap, Day, twice

@derive(Stringable, Cloneable)
class Named(Point):
    pub names: list[string] = ['a']

    pub fn new(x: int32):
        super(x)

fn main() -> None:
    let point = Point(1)
    let copy = clone(point)
    copy.x := 5
    print((point, copy, point < copy, {point, Point(1)}.len()))
    let wraps = twice(Wrap([point]))
    point.x := 7
    print(wraps)
    print((Wrap(2) > Wrap(1), Day { n: 1 } < Day { n: 2 }))
    let named = Named(4)
    let seen: Point = named
    let other = seen.clone()
    named.names.append('b')
    print((named, other))
"""
    output = (
        "(Point { x: 1, secret: 3 }, Point { x: 5, secret: 3 }, true, 1)\n"
        "[Wrap { value: [Point { x: 1, secret: 3 }] }, Wrap { value: [Point { x: 1, secret: 3 }] }]\n"
        "(true, true)\n"
        "(Named { x: 4, secret: 3, names: [a, b] }, Named { x: 4, secret: 3, names: [a] })\n"
    )
    run_with_asan(tmp_path, source, output)
