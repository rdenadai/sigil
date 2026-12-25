"""Programs whose `equals` and `hash` change the values that the runtime reads.

Coverage: docs/examples/03-advanced/16f-equality-and-hashing.sl
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan_binary, run_with_asan

pytestmark = E2E_SKIP

# The variables hold the base class, so its subclass, declared later, can replace them. `armed` starts the change.
PROGRAM = """class Item:
    pub id: int32
    pub name: string
    pub fn new(id: int32, name: string):
        self.id = id
        self.name = name

let armed: bool = false
let one: Item = Item(0, 'zero')
let row: list[Item] = []
let fixed: array[Item, 2] = ![Item(0, 'a'), Item(1, 'b')]
let seen: set[Item] = {}
let names: map[Item, string] = {}
let places: map[int32, Item] = {}
let maybe: Option[Item] = None
let pair: tuple[Item, string, Item] = (Item(0, 'a'), 'b', Item(1, 'c'))
let either: Union[Item, int32] = 1
let pairs: list[tuple[Item, string]] = []

class Key(Item):
    pub fn equals(self, other: Self) -> bool:
        if armed:
            CHANGE
        return self.id == other.id and self.name == other.name
    pub fn hash(self) -> int64:
        if armed:
            CHANGE
        return int64(self.id) % int64(2)

fn key(id: int32) -> Item:
    return Key(id, `key {id}`)

fn set_up() -> None:
    armed := false
    seen := {}
    names := {}
    places := {}
    row := [key(1), key(2), key(3)]
    for id in range(6):
        seen.add(key(id))
        names.set(key(id), `name {id}`)
        places.set(id, key(id))
    fixed.set(0, key(1))
    fixed.set(1, key(3))
    one := key(3)
    maybe := key(3)
    pair := (key(1), `text {1}`, key(3))
    either := key(3)
    pairs := [(key(1), `text {1}`), (key(3), `text {3}`)]
    armed := true

fn main() -> None:
"""
REPLACE_ALL = """armed := false
            one := Item(0, 'gone')
            row := []
            seen := {}
            names := {}
            places := {}
            maybe := None
            pair := (Item(0, 'a'), 'b', Item(1, 'c'))
            either := 1
            pairs := []"""


OPERATIONS = [
    ("one in row", "true"),
    ("row == [key(1), key(2), key(3)]", "true"),
    ("row.contains(one)", "true"),
    ("fixed.contains(one)", "true"),
    ("seen.contains(one)", "true"),
    ("seen.add(one)", "false"),
    ("seen.add(key(8))", "true"),
    ("seen.remove(one)", "true"),
    ("one in seen", "true"),
    ("seen == {key(0), key(1), key(2), key(3), key(4), key(5)}", "true"),
    ("names.get(one, 'none')", "name 3"),
    ("names.contains(one)", "true"),
    ("names.remove(one)", "name 3"),
    ("names == {one: 'other'}", "false"),
    ("places.contains(one, by=MapPart.Value)", "true"),
    ("places == {3: key(3)}", "false"),
    ("maybe.equals(maybe)", "true"),
    ("either == key(3)", "true"),
    ("one == key(3)", "true"),
    ("one.equals(one)", "true"),
    ("hash(one)", "1"),
    ("pair == (key(1), `text {1}`, key(3))", "true"),
    ("pair.equals(pair)", "true"),
    ("hash(pair) == 1", "false"),
    ("pairs == [(key(1), `text {1}`), (key(3), `text {3}`)]", "true"),
    ("{one, key(3), one, key(5)}.len()", "2"),
    ("{one: `text {1}`, key(3): 'c'}.len()", "1"),
    ("any(one, key(4)) == key(3)", "any(true, false)"),
]


def test_a_method_can_replace_every_variable(tmp_path: Path) -> None:
    """An operation keeps the values that it reads, so its variables can change under it."""
    calls = "".join(f"    set_up()\n    print({operation})\n" for operation, _ in OPERATIONS)
    calls += "    set_up()\n    names.set(one, `new {1}`)\n    print(armed)\n"
    expected = "".join(f"{value}\n" for _, value in OPERATIONS)
    run_with_asan(tmp_path, PROGRAM.replace("CHANGE", REPLACE_ALL) + calls, f"{expected}false\n")


@pytest.mark.parametrize(
    ("change", "kind", "operations"),
    [
        ("row.append(Item(9, 'new'))", "list", ["row.contains(one)", "row == [key(1), key(2), key(3)]"]),
        ("row.clear()", "list", ["one in row"]),
        ("fixed.set(1, Item(9, 'new'))", "array", ["fixed.contains(one)"]),
        ("seen.add(Item(9, 'new'))", "set", ["seen.contains(one)", "seen.add(one)", "seen.add(key(9))"]),
        ("seen.clear()", "set", ["seen.remove(one)"]),
        ("names.set(Item(9, 'new'), 'x')", "map", ["names.get(one, '')", "names.contains(one)"]),
        ("names.clear()", "map", ["names.remove(one)"]),
        ("places.clear()", "map", ["places.contains(one, by=MapPart.Value)"]),
    ],
)
def test_a_collection_cannot_change_under_its_own_operation(
    tmp_path: Path, change: str, kind: str, operations: list[str]
) -> None:
    for number, operation in enumerate(operations):
        folder = tmp_path / str(number)
        folder.mkdir()
        source = f"{PROGRAM.replace('CHANGE', change)}    set_up()\n    print({operation})\n"
        checked = run_asan_binary(binaries(folder, source)[1])
        assert checked.returncode < 0, (operation, checked.stdout, checked.stderr)
        message, place = checked.stderr.splitlines()
        assert message == f"cannot change a {kind} while a method of its elements runs", operation
        assert place.startswith("  --> program.sl:"), operation


def test_a_method_replaces_an_earlier_operand(tmp_path: Path) -> None:
    """An operand that names a variable keeps its value while a later one compares or hashes."""
    operations = [
        ("show(text, hash(k))", "[first 0] 1"),
        ("show(text, k.hash())", "[first 0] 1"),
        ("flag(text, k == key(1))", "[first 0] true"),
        ("flag(text, k != key(1))", "[first 0] false"),
        ("flag(text, k in keys)", "[first 0] true"),
        ("flag(text, keys.contains(k))", "[first 0] true"),
        ("flag(text, (k, 1) == (k, 1))", "[first 0] true"),
        ("elements(text, {k, k})", "[first 0] 1"),
        ("entries(text, {k: 1, k: 2})", "[first 0] 1"),
    ]
    source = """let armed: bool = false
let text: list[string] = []
class Key:
    pub id: int32
    pub fn new(id: int32):
        self.id = id
    pub fn equals(self, other: Self) -> bool:
        change()
        return self.id == other.id
    pub fn hash(self) -> int64:
        change()
        return int64(self.id)
fn key(id: int32) -> Key:
    return Key(id)
fn change() -> None:
    if armed:
        text := [`gone {1}`]
fn show(a: list[string], n: int64) -> string:
    return `{a} {n}`
fn flag(a: list[string], n: bool) -> string:
    return `{a} {n}`
fn elements(a: list[string], n: set[Key]) -> string:
    return `{a} {n.len()}`
fn entries(a: list[string], n: map[Key, int32]) -> string:
    return `{a} {n.len()}`
fn set_up() -> None:
    text := [`first {0}`]
    armed := true
fn main() -> None:
    let k = key(1)
    let keys = [key(1)]
"""
    source += "".join(f"    set_up()\n    print({operation})\n" for operation, _ in operations)
    run_with_asan(tmp_path, source, "".join(f"{value}\n" for _, value in operations))


# A frozen copy and a conversion hash the keys of each set and map in a value again.
COPIES = """let armed: bool = false
class Key:
    pub id: int32
    pub name: string
    pub fn new(id: int32, name: string = `key {1}`):
        self.id = id
        self.name = name
    pub fn equals(self, other: Self) -> bool:
        return self.id == other.id
    pub fn hash(self) -> int64:
        if armed:
            change()
        return int64(self.id)
protocol Named:
    name: string
class Inner:
    pub left: set[Key]
    pub right: set[Key]
    pub fn new(left: set[Key], right: set[Key]):
        self.left = left
        self.right = right
class Box:
    pub left: set[Key]
    pub next: Inner
    pub right: set[Key]
    pub fn new(left: set[Key], next: Inner, right: set[Key]):
        self.left = left
        self.next = next
        self.right = right
fn one(id: int32) -> set[Key]:
    return {Key(id)}
fn pair[T](value: T) -> tuple[T, int32]:
    return (value, 1)
let keys: set[Key] = {}
let table: map[Key, set[Key]] = {}
let rows: list[set[Key]] = []
let fixed: array[set[Key], 2] = ![one(8), one(9)]
let both: tuple[set[Key], set[Key], string] = (one(8), one(9), 'none')
let deep: list[tuple[set[Key], string]] = []
let box: Box = Box({}, Inner({}, {}), {})
fn change() -> None:
    armed := false
    CHANGE
fn set_up() -> None:
    armed := false
    keys := {Key(1), Key(2)}
    table := {Key(1): one(1), Key(2): one(2)}
    rows := [one(1), one(2)]
    fixed := ![one(1), one(2)]
    both := (one(1), one(2), `text {1}`)
    deep := [(one(1), `text {1}`), (one(2), `text {2}`)]
    box := Box(one(1), Inner(one(2), one(3)), one(4))
    armed := true
fn main() -> None:
"""
DROP_ALL = """keys := {}
    table := {}
    rows := []
    fixed := ![one(8), one(9)]
    both := (one(8), one(9), 'none')
    deep := []
    box := Box({}, Inner({}, {}), {})"""


def test_a_method_can_replace_a_value_while_it_is_copied(tmp_path: Path) -> None:
    kinds = {
        "keys": "set[Named]",
        "table": "map[Key, set[Named]]",
        "rows": "list[set[Named]]",
        "fixed": "array[set[Named], 2]",
        "both": "tuple[set[Named], set[Named], string]",
        "deep": "list[tuple[set[Named], string]]",
    }
    lines = [f"let copy_{name} = ({name}, 1)" for name in (*kinds, "box")]
    lines += [f"let call_{name} = pair({name})" for name in (*kinds, "box")]
    lines += [f"let any_{name} = (any({name}, {name}), 1)" for name in (*kinds, "box")]
    lines += [f"let named_{name}: {kind} = {name}" for name, kind in kinds.items()]
    lines += [f"let inside_{name}: tuple[{kind}, int32] = ({name}, 1)" for name, kind in kinds.items()]
    body = "".join(f"    set_up()\n    {line}\n    print(armed)\n" for line in lines)
    checks = """    let (kept, _) = copy_box
    print(kept.right.contains(Key(4)) and kept.next.right.contains(Key(3)))
    print(named_rows.len() + inside_deep.len())
    let (_, second, text) = named_both
    print(`{second.len()} {text}`)
"""
    expected = "false\n" * len(lines) + "true\n4\n1 text 1\n"
    run_with_asan(tmp_path, COPIES.replace("CHANGE", DROP_ALL) + body + checks, expected)


@pytest.mark.parametrize(
    ("change", "kind", "statement"),
    [
        ("rows.clear()", "list", "let copy = (rows, 1)"),
        ("rows.append(one(3))", "list", "let copy = (rows, 1)"),
        ("rows.append(one(3))", "list", "let copy: list[set[Named]] = rows"),
        ("fixed.set(1, one(3))", "array", "let copy = (fixed, 1)"),
        ("fixed.set(1, one(3))", "array", "let copy: array[set[Named], 2] = fixed"),
        ("keys.clear()", "set", "let copy = (keys, 1)"),
        ("table.clear()", "map", "let copy = (table, 1)"),
    ],
)
def test_a_collection_cannot_change_while_it_is_copied(tmp_path: Path, change: str, kind: str, statement: str) -> None:
    source = f"{COPIES.replace('CHANGE', change)}    set_up()\n    {statement}\n    print('copied')\n"
    checked = run_asan_binary(binaries(tmp_path, source)[1])
    assert checked.returncode < 0, (checked.stdout, checked.stderr)
    message, place = checked.stderr.splitlines()
    assert message == f"cannot change a {kind} while a method of its elements runs"
    assert place.startswith("  --> program.sl:")
