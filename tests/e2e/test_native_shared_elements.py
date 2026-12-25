"""Objects in lists, sets, maps and arrays are shared; tuples and records keep frozen copies (#320)."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import run_program, run_with_asan

BOX = """
class Box:
    pub n: int32
    pub tags: list[string] = []

    fn new(n: int32):
        self.n = n

    pub fn bump(self) -> None:
        self.n += 1
        self.tags.append(`t{self.n}`)

class Big(Box):
    override pub fn bump(self) -> None:
        self.n += 100

protocol Bumper:
    fn bump(self) -> None:
        ...

class Holder:
    pub inside: Box
    pub view: Bumper

    fn new(inside: Box, view: Bumper):
        self.inside = inside
        self.view = view

record Pair:
    tags: list[int32]
    size: int32

fn number(value: Union[int32, Box]) -> int32:
    return match value:
        n: int32 => n
        b: Box => b.n

"""

PROGRAMS = {
    "list": (
        """
    let box = Box(1)
    let items = [box]
    print(items.get(0) is box)
    items.get(0).bump()
    items.append(box)
    for item in items:
        item.bump()
    items.insert(0, Big(5))
    items.set(1, box)
    print(items.contains(box))
    items.pop()?.bump()
    print(box.n)
    print(box.tags)
    let copy = [...items]
    copy.get(0).bump()
    print(items.get(0).n)
""",
        "true\ntrue\n5\n[t2, t3, t4, t5]\n105\n",
    ),
    "map-and-set": (
        """
    let box = Box(1)
    let other = Box(1)
    let by_name: map[string, Box] = {'a': box}
    by_name.get('a', other).bump()
    by_name.set('b', box)
    for entry in iter(by_name):
        entry.value.bump()
    for value in by_name.values():
        value.bump()
    print(box.n)
    let boxes: set[Box] = {box, other, box}
    print(boxes.len())
    for each_box in boxes:
        each_box.bump()
    print(boxes.contains(box))
    print(other.n)
    let names: map[Box, string] = {box: 'x'}
    box.bump()
    print(names.get(box, 'lost'))
    print(names.get(other, 'none'))
""",
        "6\n2\ntrue\n2\nx\nnone\n",
    ),
    "array": (
        """
    let box = Box(1)
    let fixed: array[Box, 2] = ![box, Box(9)]
    fixed.get(0).bump()
    fixed.set(1, box)
    fixed.get(1).bump()
    print(box.n)
    let numbers: array[int32, 2] = ![1, 2]
    let nested: list[array[int32, 2]] = [numbers]
    nested.get(0).set(0, 7)
    print(numbers.get(0))
""",
        "3\n7\n",
    ),
    "inside-option-union-and-protocol": (
        """
    let box = Box(1)
    let maybe: list[Option[Box]] = [box, None]
    for item in maybe:
        item?.bump()
    let mixed: list[Union[int32, Box]] = [int32(4), box]
    box.bump()
    print(number(mixed.get(1)))
    let bumpers: list[Bumper] = [box, Big(1)]
    for bumper in bumpers:
        bumper.bump()
    print(box.n)
    let nested: list[list[Box]] = [[box]]
    nested.get(0).get(0).bump()
    print(box.n)
    let results: list[Result[Box, string]] = [Ok(box), Err('no')]
    match results.get(0):
        Ok(value) => value.bump()
        Err(text) => print(text)
    print(box.n)
""",
        "3\n4\n5\n6\n",
    ),
    "snapshots-stay-frozen-and-leave-the-original-free": (
        """
    let box = Box(1)
    let items = [box]
    let named: map[Box, Box] = {box: box}
    let unique: set[Box] = {box}
    let frozen = (box, items, named, unique)
    let tags: list[int32] = [1]
    let pairs = [Pair { tags: tags, size: 1 }]
    tags.append(2)
    box.bump()
    items.get(0).bump()
    for item in unique:
        item.bump()
    named.get(box, box).bump()
    print(box.n)
    print(box.tags)
    let (first, listed, _, _) = frozen
    print(first.n)
    print(listed.get(0).n)
    print(pairs.get(0).tags)
    print(tags)
""",
        "5\n[t2, t3, t4, t5]\n1\n1\n[1]\n[1, 2]\n",
    ),
    "complex-keeps-its-own-value": (
        """
    let z: complex = 1 + 2i
    let values: tuple[complex, ...] = (z, z)
    let (first, ...rest) = values
    print(rest ?? values)
    let again = values
    print(first)
    print(again)
    let some: any[complex] = any(z, first)
    print(some)
""",
        "(1+2i,)\n1+2i\n(1+2i, 1+2i)\nany(1+2i, 1+2i)\n",
    ),
    "pipelines-and-generators": (
        """
    let box = Box(1)
    let items = [box, Big(1)]
    let big = try items |> filter(lambda item: Box -> bool => item.n < 50) |> to_list
    big.get(0).bump()
    try items |> each(lambda item: Box -> None => item.bump())
    print(box.n)
    let cursor = iter(items)
    box.bump()
    match next(cursor):
        Ok(found) => print(found?.n ?? 0)
        Err(_) => print('bad')
""",
        "3\n4\n",
    ),
}


@pytest.mark.parametrize("name", PROGRAMS)
def test_objects_in_collections_are_shared(tmp_path: Path, name: str) -> None:
    body, expected = PROGRAMS[name]
    run_with_asan(tmp_path, f"{BOX}fn main() -> Result[None, PipelineError]:{body}    return Ok(None)\n", expected)


def test_a_class_can_hold_a_list_of_itself(tmp_path: Path) -> None:
    source = """
class Node:
    pub name: string
    pub kids: list[Node] = []
    pub named: map[string, Node] = {}

    fn new(name: string):
        self.name = name

    pub fn add(self, name: string) -> Node:
        let kid = Node(name)
        self.kids.append(kid)
        self.named.set(name, kid)
        return kid

    pub fn count(self) -> int32:
        let total: int32 = 1
        for kid in self.kids:
            total += kid.count()
        return total

fn main() -> None:
    let root = Node('root')
    root.add('a').add('b')
    root.kids.get(0).add('c')
    root.named.get('a', root).add('d')
    print(root.count())
"""
    run_with_asan(tmp_path, source, "5\n")


MORE = {
    "set-and-reverse-on-an-object-that-holds-itself": (
        """
class Node:
    pub kids: list[Node] = []
    pub named: map[int32, Node] = {}

fn main() -> None:
    let n = Node()
    n.kids.append(n)
    n.kids.append(n)
    n.kids.set(0, n)
    n.kids.reverse()
    n.named.set(1, n)
    n.named.set(1, n)
    print(n.kids.get(1) is n)
    n.kids.clear()
    n.named.clear()
    let top = Node()
    for i in 0..40:
        let next = Node()
        next.kids.append(top)
        next.kids.append(top)
        top := next
    let tops = [top]
    tops.set(0, top)
    print(tops.len())
""",
        "true\n1\n",
    ),
    "a-union-with-a-complex-part": (
        """
record C:
    z: complex
    n: int32

fn main() -> None:
    let z: complex = 1 + 2i
    let v: tuple[Union[string, C], ...] = (`a{z}`, C { z: z, n: 1 })
    let (a, ...rest) = v
    match a:
        text: string => print(text)
        c: C => print(c.n)
""",
        "a1+2i\n",
    ),
    "a-conversion-to-a-protocol-shares-the-objects": (
        """
fn all_up(items: list[Bumper]) -> None:
    for item in items:
        item.bump()

fn main() -> None:
    let box = Box(0)
    let boxes: list[Box] = [box]
    all_up(boxes)
    print(box.n)
    let named: map[string, Bumper] = {'a': box}
    let source: map[string, Box] = {'a': box}
    let views: map[string, Bumper] = source
    for view in views.values():
        view.bump()
    let unique: set[Box] = {box}
    let seen: set[Bumper] = unique
    for view in seen:
        view.bump()
    let fixed: array[Box, 1] = ![box]
    let held: array[Bumper, 1] = fixed
    held.get(0).bump()
    let nested: list[list[Box]] = [boxes]
    let rows: list[list[Bumper]] = nested
    all_up(rows.get(0))
    print(box.n)
    let some: list[Option[Box]] = [box, None]
    let maybe: list[Option[Bumper]] = some
    for item in maybe:
        item?.bump()
    let wrapped: list[Option[Bumper]] = boxes
    for item in wrapped:
        item?.bump()
    let good: list[Result[Box, string]] = [Ok(box)]
    let same: list[Result[Bumper, string]] = good
    for item in same:
        match item:
            Ok(view) => view.bump()
            Err(_) => print('bad')
    print(box.n)
    let kept = (boxes, 1)
    let (frozen, _) = kept
    let shown: list[Bumper] = frozen
    print(shown.len())
""",
        "1\n5\n8\n1\n",
    ),
    "a-tuple-freezes-an-object-behind-a-protocol": (
        """
protocol Shown:
    fn bump(self) -> None:
        ...
    fn show(self) -> int32:
        ...

class Dog:
    n: int32 = 0
    pub fn bump(self) -> None:
        self.n += 1
    pub fn show(self) -> int32:
        return self.n

fn main() -> None:
    let dog = Dog()
    let seen: Shown = dog
    let maybe: Option[Shown] = dog
    let direct: tuple[Shown, int32] = (dog, 1)
    let listed: list[tuple[Shown, int32]] = [(seen, 1)]
    let optional: tuple[Option[Shown], int32] = (maybe, 1)
    let many: tuple[Shown, ...] = (seen, dog)
    let inside: tuple[list[Option[Shown]], int32] = ([maybe], 1)
    dog.bump()
    let (a, _) = direct
    let (b, _) = listed.get(0)
    let (c, _) = optional
    let (d, ..._) = many
    let (e, _) = inside
    print([a.show(), b.show(), c?.show() ?? 9, d.show(), e.get(0)?.show() ?? 9])
    print(dog.show())
""",
        "[0, 0, 0, 0, 0]\n1\n",
    ),
    "a-converting-spread-shares-nested-objects": (
        """
fn main() -> None:
    let box = Box(0)
    let rows: list[list[Box]] = [[box]]
    let maybe: list[list[Option[Box]]] = [...rows]
    let views: list[list[Bumper]] = [...rows]
    let named: list[map[string, Box]] = [{'a': box}]
    let seen: list[map[string, Bumper]] = [...named]
    box.n := 3
    maybe.get(0).append(None)
    views.get(0).get(0).bump()
    seen.get(0).values().get(0).bump()
    print([int64(box.n), maybe.get(0).len(), rows.get(0).len()])
""",
        "[5, 2, 1]\n",
    ),
    "a-tuple-copies-a-junction": (
        """
class Keeper:
    pub each: any[Box]

    fn new(each: any[Box]):
        self.each = each

fn main() -> None:
    let each: any[Box] = any(Big(0), Big(1))
    let direct = (each, 1)
    let listed = ([each], 1)
    let many: tuple[any[Box], ...] = (each, each)
    let kept = (Keeper(each), 1)
    let views: any[Bumper] = any(Big(5))
    let shown = ([views], 1)
    each.bump()
    each.n := 7
    views.bump()
    let (a, _) = direct
    let (b, _) = listed
    let (c, ..._) = many
    let (d, _) = kept
    print(each.n)
    print(a.n)
    let first = b.get(0)
    print(first.n)
    print(c.n)
    let held = d.each
    print(held.n)
""",
        "any(7, 7)\n" + "any(0, 1)\n" * 4,
    ),
    "a-finally-inside-a-destructor-releases-in-order": (
        """
class Source:
    pub it: Iterator[int32]

    fn new(it: Iterator[int32]):
        self.it = it

fn inner() -> Iterator[int32]:
    try:
        yield 1
    finally:
        print('inner')

fn work() -> Iterator[int32]:
    try:
        yield 5
    finally:
        let h = Source(inner())
        let _ = next(h.it)
        h := Source(inner())
        print('after')

fn once() -> None:
    let h = Source(work())
    let _ = next(h.it)
    print('leave')

fn main() -> None:
    once()
    print('end')
""",
        "leave\ninner\nafter\nend\n",
    ),
    "a-long-chain-is-released": (
        """
class Link:
    pub next: list[Link] = []
    pub other: Option[Link] = None

fn main() -> None:
    let first = Link()
    let last = first
    for i in 0..300000:
        let link = Link()
        if i % 2 == 0:
            last.next.append(link)
        else:
            last.other := link
        last := link
    print('built')
""",
        "built\n",
    ),
}


@pytest.mark.parametrize("name", MORE)
def test_shared_objects_stay_correct(tmp_path: Path, name: str) -> None:
    source, expected = MORE[name]
    run_with_asan(tmp_path, BOX + source, expected)


FROZEN_WRITES = {
    "field": "    let held = ([box], 1)\n    let (first, _) = held\n    first.get(0).n := 5\n",
    "method": "    let held = (box, 1)\n    let (first, _) = held\n    first.bump()\n",
    "loop": "    let boxes: tuple[Box, ...] = (box,)\n    for item in boxes:\n        item.bump()\n",
    "spread": "    let held = ([box], 1)\n    let (first, _) = held\n    let own = [...first]\n    own.get(0).bump()\n",
    "field-of-a-field": "    let held = (Holder(box, box), 1)\n    let (first, _) = held\n    first.inside.bump()\n",
    "protocol-field": "    let held = (Holder(box, box), 1)\n    let (first, _) = held\n    first.view.bump()\n",
    "junction-field": "    let held = (any(box, Box(2)), 1)\n    let (first, _) = held\n    first.n := 5\n",
    "junction-method": "    let held = (any(box, Box(2)), 1)\n    let (first, _) = held\n    first.bump()\n",
    "protocol": "    let view: tuple[Bumper, int32] = (box, 1)\n    let (first, _) = view\n    first.bump()\n",
    "conversion": "    let held = ([box], 1)\n    let (first, _) = held\n    let views: list[Bumper] = first\n    views.get(0).bump()\n",
}


@pytest.mark.parametrize("name", FROZEN_WRITES)
def test_an_object_in_a_tuple_cannot_change(tmp_path: Path, name: str) -> None:
    body = FROZEN_WRITES[name]
    result = run_program(
        tmp_path,
        f"{BOX}fn main() -> None:\n    let box = Box(1)\n{body}    print('changed')\n",
        capture_native_output=True,
    )
    # A write through a junction runs in an adapter, which has no position.
    line = {"field": "42:20", "junction-field": ""}.get(name, "10:16")
    place = f"  --> program.sl:{line}\n" if line else ""
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr == f"cannot change a frozen object\n{place}"
