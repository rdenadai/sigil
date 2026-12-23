"""Objects in lists, sets, maps and arrays are shared; tuples and records keep frozen copies (#320)."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import run_with_asan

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
