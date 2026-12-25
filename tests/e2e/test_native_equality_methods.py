"""`==`, `in`, sets, map keys and `hash(x)` with the methods of a class, as in 03-advanced/16f-equality-and-hashing.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_with_asan

pytestmark = E2E_SKIP

KEY = """class Key:
    pub id: int32
    pub name: string

    pub fn new(id: int32, name: string):
        self.id = id
        self.name = name

    pub fn equals(self, other: Self) -> bool:
        return self.id == other.id

    pub fn hash(self) -> int64:
        return int64(self.id) % int64(3)

fn key(id: int32) -> Key:
    return Key(id, `key {id}`)

"""


def check(tmp_path: Path, classes: str, body: list[tuple[str, str]], before: str = "") -> None:
    statements = "".join(f"    print({expression})\n" for expression, _ in body)
    run_with_asan(
        tmp_path, f"{classes}\nfn main() -> None:\n{before}{statements}", "".join(f"{value}\n" for _, value in body)
    )


def test_every_operation_uses_equals(tmp_path: Path) -> None:
    before = """    let one: Option[Key] = key(1)
    let again: Option[Key] = key(1)
    let good: Result[Key, string] = Ok(key(1))
    let same: Result[Key, string] = Ok(key(1))
    let wide: Union[Key, int32] = key(1)
    let other: Union[Key, int32] = key(1)
    let names = {key(1): 'one', key(2): 'two', key(1): 'uno'}
    let seen = {key(1), key(1), key(4), key(2)}
    let fixed: array[Key, 2] = ![key(1), key(2)]
"""
    body = [
        ("key(1) == key(1)", "true"),
        ("key(1) != key(1)", "false"),
        ("key(1) == key(2)", "false"),
        ("key(1) is key(1)", "false"),
        ("key(1) in [key(2), key(1)]", "true"),
        ("key(3) not in [key(2), key(1)]", "true"),
        ("[key(2), key(1)].contains(key(1))", "true"),
        ("[key(1)] == [key(1)]", "true"),
        ("[key(1)] == [key(2)]", "false"),
        ("fixed.contains(key(2))", "true"),
        ("fixed == ![key(1), key(2)]", "true"),
        ("(key(1), 'a') == (key(1), 'a')", "true"),
        ("(key(1), 'a') == (key(2), 'a')", "false"),
        ("one == again", "true"),
        ("good == same", "true"),
        ("wide == other", "true"),
        ("any(key(1), key(2)) == key(2)", "any(false, true)"),
        ("names.len()", "2"),
        ("names.get(key(1), 'none')", "uno"),
        ("names.contains(key(2))", "true"),
        ("names.contains(key(5))", "false"),
        ("key(2) in names", "true"),
        ("names == {key(2): 'two', key(1): 'uno'}", "true"),
        ("names.remove(key(1))", "uno"),
        ("names.len()", "1"),
        ("{1: key(1)}.contains(key(1), by=MapPart.Value)", "true"),
        ("{1: key(1)} == {1: key(1)}", "true"),
        ("seen.len()", "3"),
        ("seen.add(key(4))", "false"),
        ("seen.remove(key(4))", "true"),
        ("seen.contains(key(4))", "false"),
        ("seen == {key(2), key(1)}", "true"),
        ("hash(key(5))", "2"),
        ("key(5).hash()", "2"),
        ("hash((key(1), 1)) == hash((key(4), 1))", "true"),
    ]
    check(tmp_path, KEY, body, before)


def test_a_class_without_equals_keeps_identity(tmp_path: Path) -> None:
    classes = "class Plain:\n    pub size: int32 = 1\n"
    body = [
        ("a == a", "true"),
        ("a == Plain()", "false"),
        ("{a, a, Plain()}.len()", "2"),
        ("hash(a) == hash(a)", "true"),
        ("a.equals(b)", "false"),
    ]
    check(tmp_path, classes, body, "    let a = Plain()\n    let b = Plain()\n")


HIERARCHY = """class Base:
    pub size: int32 = 0

class Left(Base):
    pub fn equals(self, other: Self) -> bool:
        return true
    pub fn hash(self) -> int64:
        return 1

class Right(Base):
    pub fn equals(self, other: Self) -> bool:
        return true

class LeftChild(Left):
    pub extra: string = 'x'

class Strict(Left):
    pub override fn equals(self, other: Left) -> bool:
        return self is other

protocol Sizeable:
    size: int32
"""


def test_objects_compare_the_same_through_every_type(tmp_path: Path) -> None:
    before = """    let plain: Base = Base()
    let left: Base = Left()
    let twin: Base = Left()
    let right: Base = Right()
    let mirror: Base = Right()
    let child: Base = LeftChild()
    let strict: Left = Strict()
    let first: Left = Left()
    let a: Sizeable = Left()
    let b: Sizeable = LeftChild()
    let c: Sizeable = Right()
    let d: Sizeable = Base()
"""
    body = [
        ("left == twin", "true"),
        ("left == child", "true"),
        ("child == left", "true"),
        ("right == mirror", "true"),
        # Another class gives `equals`, or none does: both orders give false.
        ("left == right", "false"),
        ("right == left", "false"),
        ("left == plain", "false"),
        ("plain == left", "false"),
        ("plain == plain", "true"),
        # The method of the left operand decides.
        ("strict == first", "false"),
        ("first == strict", "true"),
        ("a == b", "true"),
        ("b == a", "true"),
        ("a == c", "false"),
        ("c == d", "false"),
        ("d == d", "true"),
        ("hash(a) == hash(b)", "true"),
        # `Right` has no `hash`, so its objects all have one hash where a base class is the key.
        ("{plain, left, twin, right, mirror, child}.len()", "3"),
        ("{a, b, c, d}.len()", "3"),
    ]
    check(tmp_path, HIERARCHY, body, before)


def test_several_bases_and_an_abstract_one(tmp_path: Path) -> None:
    classes = """class Named:
    pub name: string = 'n'

class Numbered:
    pub number: int32 = 2
    pub fn equals(other: Self) -> bool:
        return self.number == other.number
    pub fn hash() -> int64:
        return int64(self.number)

class Both(Named, Numbered):
    pub more: int32 = 3

abstract class Shape:
    pub fn equals(self, other: Self) -> bool:
        pass
    pub fn hash(self) -> int64:
        return 1

class Square(Shape):
    pub side: int32 = 1
    pub override fn equals(self, other: Shape) -> bool:
        return true
"""
    before = """    let both: Numbered = Both()
    let number = Numbered()
    let first: Named = Both()
    let second: Named = Both()
    let square: Shape = Square()
    let other: Shape = Square()
"""
    body = [
        ("both == number", "true"),
        ("number == both", "true"),
        ("{both, number}.len()", "1"),
        ("first == second", "true"),
        ("first == Named()", "false"),
        ("square == other", "true"),
        ("{square, other}.len()", "1"),
    ]
    check(tmp_path, classes, body, before)


GENERIC = (
    KEY
    + """class Box[T]:
    pub value: T
    pub fn new(value: T):
        self.value = value
    pub fn equals(self, other: Self) -> bool:
        return self.value == other.value
    pub fn hash(self) -> int64:
        return hash(self.value)

class NumberBox(Box[int32]):
    pub extra: int32 = 1

class ChildBox[U](Box[U]):
    pub extra: int32 = 1

class Plain:
    pub size: int32 = 1

record Point:
    x: int32

fn equal[T: Equatable](a: T, b: T) -> bool:
    return a.equals(b) and a == b and [a].equals([b])

fn code[T: Hashable](value: T) -> bool:
    return value.hash() == hash(value) and hash((value, 1)) == hash((value, 1))

fn distinct[T](values: list[T]) -> int64:
    let seen: set[T] = {}
    for value in values:
        seen.add(value)
    return seen.len()
"""
)


def test_generic_code_uses_the_operation_of_each_type(tmp_path: Path) -> None:
    before = "    let plain = Plain()\n    let one = 1\n    let number: Box[int32] = NumberBox(1)\n"
    body = [
        ("equal(1, 1)", "true"),
        ("equal(1.5, 2.5)", "false"),
        ("equal('a', 'a')", "true"),
        ("equal([1], [1])", "true"),
        ("equal({'a': 1}, {'a': 1})", "true"),
        ("equal(Point { x: 1 }, Point { x: 1 })", "true"),
        ("equal(plain, plain)", "true"),
        ("equal(Plain(), Plain())", "false"),
        ("equal(key(1), key(1))", "true"),
        ("equal((key(1), 2), (key(1), 2))", "true"),
        ("equal(Box(key(1)), Box(key(1)))", "true"),
        ("equal(NumberBox(1), NumberBox(1))", "true"),
        ("equal(ChildBox('a'), ChildBox('a'))", "true"),
        ("number == Box(1)", "true"),
        ("code(1) and code('a') and code(true) and code(2.5)", "true"),
        ("code(key(4)) and code(plain) and code(Point { x: 1 })", "true"),
        ("code(ChildBox(key(1))) and code(NumberBox(3))", "true"),
        ("distinct([key(1), key(1), key(2)])", "2"),
        ("distinct([Box(1), Box(1)])", "1"),
        ("one.equals(1)", "true"),
        ("one.hash() == hash(1)", "true"),
    ]
    check(tmp_path, GENERIC, body, before)


def test_the_protocols_as_the_types_of_values(tmp_path: Path) -> None:
    classes = (
        f"{KEY}record Point:\n    x: int32\nfn agree(a: Equatable, b: Equatable) -> bool:\n    return a.equals(b)\n"
    )
    before = "".join(
        f"    let {name}: Hashable = {value}\n"
        for name, value in [("a", "key(1)"), ("b", "key(1)"), ("c", "Point { x: 1 }"), ("d", "Point { x: 1 }")]
    )
    body = [
        ("a.equals(b)", "true"),
        ("agree(a, b)", "true"),
        ("a.hash()", "1"),
        ("c.equals(d)", "true"),
        ("agree(c, d)", "true"),
        ("c.hash() == hash(d)", "true"),
        ("a == c", "false"),
        ("{a, b, c, d}.len()", "2"),
    ]
    check(tmp_path, classes, body, before)


def test_a_persistent_collection_compares_its_elements_with_equals(tmp_path: Path) -> None:
    classes = f"""from std.data.collections import PersistentMap, PersistentSet, PersistentVector
{KEY}
fn code[T: Hashable](value: T) -> int64:
    return value.hash()

fn row(id: int32) -> PersistentVector[Key]:
    return PersistentVector([key(id)])

fn table(id: int32) -> PersistentMap[Key, int32]:
    return PersistentMap({{key(id): 1}})

fn group(id: int32) -> PersistentSet[Key]:
    return PersistentSet({{key(id)}})
"""
    body = [
        ("row(1) == row(1)", "true"),
        ("row(1) == row(2)", "false"),
        ("{row(1), row(1), row(2)}.len()", "2"),
        ("{row(1): 'one'}.get(row(1), 'none')", "one"),
        ("code(row(1)) == hash(row(1))", "true"),
        ("(row(1), 1) == (row(1), 1)", "true"),
        ("{table(1), table(1)}.len()", "1"),
        ("table(1).get(key(1), 0)", "1"),
        ("{group(1), group(1)}.len()", "1"),
        ("group(1).contains(key(1))", "true"),
    ]
    check(tmp_path, classes, body)


def test_a_matrix_is_equatable(tmp_path: Path) -> None:
    classes = "fn same[T: Equatable](a: T, b: T) -> bool:\n    return a.equals(b)\n"
    before = "    let a: Matrix[int32] = m![1, 2]\n    let b: Matrix[int32] = m![1, 2]\n"
    check(tmp_path, classes, [("same(a, b)", "true"), ("same([a], [b])", "true"), ("a.equals(b)", "true")], before)


def test_modules_agree_on_the_equality_of_a_class(tmp_path: Path) -> None:
    (tmp_path / "keys.sl").write_text("""module keys
export class Base:
    pub id: int32
    pub fn new(id: int32):
        self.id = id
export class Key(Base):
    pub fn equals(self, other: Self) -> bool:
        return self.id == other.id
    pub fn hash(self) -> int64:
        return int64(self.id)
export protocol Identified:
    id: int32
export fn same(a: Base, b: Base) -> bool:
    return a == b
export fn agree(a: Identified, b: Identified) -> bool:
    return a == b
export fn count(values: list[Base]) -> int64:
    let seen: set[Base] = {}
    for value in values:
        seen.add(value)
    return seen.len()
""")
    program = tmp_path / "program.sl"
    program.write_text("""from keys import Base, Key, Identified, agree, count, same
class Child(Key):
    pub extra: int32 = 1
class Own(Base):
    pub fn equals(self, other: Self) -> bool:
        return true
fn main() -> None:
    print(`{same(Key(1), Key(1))} {same(Child(1), Key(1))} {same(Own(1), Own(2))} {same(Own(1), Key(1))}`)
    print(`{agree(Key(1), Child(1))} {agree(Own(1), Own(2))} {agree(Own(1), Key(1))}`)
    let here: Identified = Key(1)
    print(agree(here, Key(1)))
    print(count([Key(1), Child(1), Own(1), Own(2), Base(1), Base(1)]))
""")
    result = compile_program(program, tmp_path / "build", "--run")
    assert result.stdout == "true true true false\ntrue true false\ntrue\n4\n", result.stderr


def test_a_generic_module_finds_the_methods_of_a_subclass(tmp_path: Path) -> None:
    """A type argument can be a base class whose subclass, which another module declares, has the methods."""
    (tmp_path / "items.sl").write_text("""module items
export class Item:
    pub id: int32
    pub fn new(id: int32):
        self.id = id
export class Pair[T](Item):
    pub value: T
    pub fn new(id: int32, value: T):
        super(id)
        self.value = value
    pub fn equals(self, other: Self) -> bool:
        return self.value == other.value
    pub fn hash(self) -> int64:
        return hash(self.value)
    pub fn to_string(self) -> string:
        return `pair {self.value}`
""")
    (tmp_path / "inner.sl").write_text("""module inner
export fn has[T](values: list[T], value: T) -> bool:
    return value in values
""")
    (tmp_path / "tools.sl").write_text("""module tools
import inner
export fn same[T](a: T, b: T) -> bool:
    return a == b
export fn count[T](a: T, b: T) -> int64:
    return {(a, 1), (b, 1)}.len()
export fn text[T](a: T) -> string:
    return string([a])
export fn has[T](values: list[T], value: T) -> bool:
    return inner.has(values, value)
export class Box[T]:
    pub value: T
    pub fn new(value: T):
        self.value = value
    pub fn same(self, other: Box[T]) -> bool:
        return self.value == other.value
    pub fn text(self) -> string:
        return string([self.value])
    pub fn one_of(self, values: set[T]) -> bool:
        return values.contains(self.value)
""")
    classes = """from std.data.collections import PersistentMap, PersistentSet, PersistentVector
from items import Item, Pair
from tools import Box
import tools
class Key(Item):
    pub fn equals(self, other: Self) -> bool:
        return self.id == other.id
    pub fn hash(self) -> int64:
        return int64(self.id)
    pub fn to_string(self) -> string:
        return `key {self.id}`
"""
    before = """    let a: Item = Key(1)
    let b: Item = Key(1)
    let c: Item = Pair(1, 'x')
    let d: Item = Pair(2, 'x')
    let table = PersistentMap[Item, int32]({a: 7}).set(c, 8)
"""
    body = [
        ("tools.same(a, b)", "true"),
        ("tools.same(c, d)", "true"),
        ("tools.same(a, c)", "false"),
        ("tools.same(Item(1), Item(1))", "false"),
        ("tools.count(a, b)", "1"),
        ("tools.count(c, d)", "1"),
        ("tools.text(a)", "[key 1]"),
        ("tools.text(c)", "[pair x]"),
        ("tools.has([a], b)", "true"),
        ("Box[Item](a).same(Box[Item](b))", "true"),
        ("Box[Item](a).text()", "[key 1]"),
        ("Box[Item](a).one_of({b})", "true"),
        ("table.contains(b)", "true"),
        ("table.get(d, 0)", "8"),
        ("table == PersistentMap[Item, int32]({d: 8, b: 7})", "true"),
        ("PersistentSet[Item]({a}).add(b).len()", "1"),
        ("PersistentVector[Item]([a]) == PersistentVector[Item]([b])", "true"),
    ]
    check(tmp_path, classes, body, before)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            """effect Ask:
    fn number(name: string) -> int32:
        ...
fn work(keys: list[Key]) -> bool & {Ask}:
    let wanted = key(perform Ask.number('a'))
    let seen = {key(1)}
    seen.add(key(perform Ask.number('b')))
    let names = {key(perform Ask.number('c')): 1}
    return wanted in keys and wanted == key(perform Ask.number('d')) and seen.len() == 1 and names.contains(wanted)
fn main() -> None:
    let result = handle work([key(1)]):
        effect Ask.number(name) => resume 1
    print(result)
""",
            "true\n",
        ),
        (
            """effect Ask:
    fn number() -> int32:
        ...
fn work() -> string & {Ask}:
    let codes = [hash(perform Ask.number()), hash(5)]
    let same = hash(perform Ask.number()) + int64(1) == max(hash(perform Ask.number()), hash(5)) + int64(1)
    return `{hash(perform Ask.number()) == hash(5)} {codes.get(0) == codes.get(1)} {same}`
fn main() -> None:
    let result = handle work():
        effect Ask.number() => resume 5
    print(result)
""",
            "true true true\n",
        ),
        (
            """async fn load(id: int32) -> Key:
    return key(id)
async fn main() -> None:
    let one = key(1)
    print((await load(1)) == one)
    let seen = {await load(1), await load(1), key(2)}
    print(seen.len())
    print(seen.contains(await load(2)))
    print([(one, 1)] == [(await load(1), 1)])
""",
            "true\n2\ntrue\ntrue\n",
        ),
    ],
)
def test_effects_and_async_functions(tmp_path: Path, body: str, expected: str) -> None:
    run_with_asan(tmp_path, KEY + body, expected)


def test_a_replaced_value_is_a_change_without_a_call(tmp_path: Path) -> None:
    """Iteration ends when a loop changes its collection. Whether a write changes it never asks `equals`."""
    source = KEY.replace("return self.id == other.id", "print('equals')\n        return self.id == other.id")
    source += """fn main() -> None:
    let keys = [key(1)]
    let table = {'a': [{key(1)}]}
    keys.set(0, key(1))
    table.set('a', [{key(1)}])
    print('done')
"""
    run_with_asan(tmp_path, source, "done\n")
