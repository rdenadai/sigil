"""Exercise derived class methods and their standard time runtime in the Sigil compiler."""

import os
import signal
import subprocess
from pathlib import Path

import pytest

from src import main as compiler
from src.cli.toolchain import LinkOptions
from src.runtime_sources import RuntimeParts

EXAMPLES = Path(__file__).resolve().parents[2] / "docs" / "examples"


@pytest.mark.e2e
def test_native_derived_class_protocols(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "count.sl"
    source.write_text(
        """@derive(Stringable, Equatable, Hashable, Comparable, Cloneable, Addable, Subtractable, Negatable, Default)
class Count:
    amount: int64

    fn new(amount: int64):
        self.amount = amount

@derive(Cloneable)
class Bag[T]:
    values: list[T]

    fn new(values: list[T]):
        self.values = values

    pub fn append(self, value: T):
        self.values.append(value)

    pub fn count(self) -> int64:
        return self.values.len()

fn main():
    let count = Count(5)
    print(count)
    print(count == Count(5))
    print(count < Count(9))
    print(count.compare(Count(9)))
    let names = {count: 'five'}
    print(names.get(Count(5), 'missing'))
    print(Count.default())
    print(count + Count(4))
    print(count - Count(4))
    print(-count)
    print(count.clone() is count)
    let bag = Bag[int64]([1, 2])
    let copy = bag.clone()
    copy.append(3)
    print(bag.count())
    print(copy.count())
""",
        encoding="utf-8",
    )
    expected = (
        "Count { amount: 5 }\ntrue\ntrue\n-1\nfive\nCount { amount: 0 }\nCount { amount: 9 }\n"
        "Count { amount: 1 }\nCount { amount: -5 }\nfalse\n2\n3\n"
    )
    assert native_output(native_codegen, tmp_path, source, RuntimeParts()) == expected


@pytest.mark.e2e
def test_native_copies_of_generic_and_nested_values(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "copies.sl"
    source.write_text(
        """@derive(Cloneable)
class Item:
    pub count: int64

    fn new(count: int64):
        self.count = count

fn copy[T: Cloneable](value: T) -> T:
    return clone(value)

fn copy_member[T: Cloneable](value: T) -> T:
    return value.clone()

fn main():
    let original = Item(1)
    let list_of = [original]
    let copied = copy(list_of)
    let item = copied.get(0)
    item.count := 2
    print(original.count)
    print(item.count)
    let table = {'nested': [[original]]}
    let cloned = table.clone()
    let rows = cloned.get('nested', [])
    let selected = rows.get(0).get(0)
    selected.count := 3
    print(original.count)
    print(selected.count)
    let optional: Option[list[Item]] = [Item(4)]
    let other = copy_member(optional) ?? []
    print(other.get(0).count)
    let text = clone('retained value')
    print(text)
    print(clone(Item(5)).count)
""",
        encoding="utf-8",
    )
    assert native_output(native_codegen, tmp_path, source, RuntimeParts()) == "1\n2\n1\n3\n4\nretained value\n5\n"


@pytest.mark.e2e
def test_native_class_derivations_depend_on_field_types(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "box.sl"
    source.write_text(
        """class Plain:
    pub x: int32 = 1

@derive(Stringable, Equatable, Hashable, Comparable, Cloneable)
class Box[T]:
    pub value: T

    fn new(value: T):
        self.value = value

fn main():
    let copied = clone(Box([1, 2]))
    print(copied)
    print(Box(1) < Box(2))
    print({Box('a')})
    print(Box(Plain()))
""",
        encoding="utf-8",
    )
    assert native_output(native_codegen, tmp_path, source, RuntimeParts()) == (
        "Box { value: [1, 2] }\ntrue\n{Box { value: a }}\nBox { value: Plain }\n"
    )


@pytest.mark.e2e
def test_native_documented_comparable_program(native_codegen: Path, tmp_path: Path) -> None:
    example = EXAMPLES / "03-advanced/16g-comparable.sl"
    expected = (
        "[0.9, 1.2, 1.10]\ntrue\ntrue\n1.5\n[cook, shop, sweep, rest]\ntrue\n"
        "[(1.0, final), (2.0, alpha), (2.0, beta)]\n3\npear\n1.10\n"
    )
    assert native_output(native_codegen, tmp_path, example, RuntimeParts()) == expected


@pytest.mark.e2e
def test_native_ordering_retains_results_and_short_circuits(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "order.sl"
    source.write_text(
        """let calls: int32 = 0
@derive(Comparable)
class Key:
    pub position: int32
    fn new(position: int32):
        self.position = position

fn made(position: int32) -> Key:
    calls := calls + 1
    return Key(position)

fn order[T: Comparable](left: T, right: T) -> int32:
    return left.compare(other=right)

fn key(value: int32) -> tuple[int32, int32]:
    return (-value, value)

fn main():
    let argument = (2,)
    print((1).compare(...argument))
    print(b'\\xff'.compare(b'\\001'))
    print(b'\\n'.compare(b'A'))
    print(order(1, 3))
    print(order(Key(2), Key(1)))
    let earlier = made(1)
    let tied = made(1)
    print(max(earlier, tied) is earlier)
    print(min((Key(2), 'second'), (Key(1), 'first')))
    print(made(3) < made(2) < made(1))
    print(calls)
    let items = [1, 2, 3]
    items.sort(by=key)
    print(items)
""",
        encoding="utf-8",
    )
    expected = "-1\n1\n-1\n-1\n1\ntrue\n(Key, first)\nfalse\n4\n[3, 2, 1]\n"
    assert native_output(native_codegen, tmp_path, source, RuntimeParts()) == expected


@pytest.mark.e2e
def test_native_documented_equality_program(native_codegen: Path, tmp_path: Path) -> None:
    example = EXAMPLES / "03-advanced/16f-equality-and-hashing.sl"
    expected = "true\nfalse\ntrue\ntrue\n{1250 cents, 100 cents}\nhome\ntrue\ntrue\nfalse\ntrue\n1\n2\n1\ntrue\ntrue\n"
    assert native_output(native_codegen, tmp_path, example, RuntimeParts()) == expected


@pytest.mark.e2e
def test_native_class_equality_roots_and_hashes(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "keys.sl"
    source.write_text(
        """let calls: int32 = 0

class Base:
    pub n: int32 = 0

class Left(Base):
    pub fn equals(self, other: Self) -> bool:
        return true
    pub fn hash(self) -> int64:
        return 7

class Child(Left):
    pub override fn hash(self) -> int64:
        calls += 1
        return 7

class Right(Base):
    pub fn equals(self, other: Self) -> bool:
        return true

class Strict(Left):
    pub override fn equals(self, other: Left) -> bool:
        return self is other

fn same[T: Equatable](a: T, b: T) -> bool:
    return [a].equals([b])

fn code[T: Hashable](value: T) -> int64:
    return value.hash()

fn main():
    let parent: Base = Left()
    let child: Base = Child()
    let plain: Base = Base()
    let first: Base = Right()
    let second: Base = Right()
    let strict: Left = Strict()
    let other: Left = Left()
    print(parent == child)
    print(parent.equals(child))
    print(parent == plain)
    print(first == parent)
    print(first == second)
    print(strict == other)
    print(other == strict)
    print(hash(child))
    print(calls)
    print(hash(first))
    print(code(other))
    print(code(-8))
    print({parent, child, first, second}.len())
    print(same(parent, child))
    let some: Option[int32] = 8
    let empty: Option[int32] = None
    print(hash(some))
    print(hash(empty))
    print((8).equals(other=8))
""",
        encoding="utf-8",
    )
    expected = "true\ntrue\nfalse\nfalse\ntrue\nfalse\ntrue\n7\n1\n0\n7\n4294967288\n2\ntrue\n9\n0\ntrue\n"
    assert native_output(native_codegen, tmp_path, source, RuntimeParts()) == expected


@pytest.mark.e2e
def test_native_unavailable_derived_method_through_base_aborts(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "subclass.sl"
    source.write_text(
        """class Plain:
    pub n: int32 = 1
@derive(Cloneable)
class Base:
    pub n: int32 = 2
@derive(Cloneable)
class Sub[T](Base):
    pub value: T
    fn new(value: T):
        self.value = value
fn main():
    let base: Base = Sub(Plain())
    let duplicated = clone(base)
    print(duplicated.n)
""",
        encoding="utf-8",
    )
    assert native_output(native_codegen, tmp_path, source, RuntimeParts(), exit_code=-signal.SIGABRT) == ""


@pytest.mark.e2e
def test_native_documented_time_program(native_codegen: Path, tmp_path: Path) -> None:
    parts = RuntimeParts(async_runtime=True, event_loop=True, files=True, environment=True, optimize=True)
    expected = "6150s\n102.5\n-250ms\n100ms\n200ms\n400ms\n500ms\na minute\ntrue\n1766534400s\nfalse\ntrue\ntrue\n"
    assert native_output(native_codegen, tmp_path, EXAMPLES / "02-intermediate/25-time.sl", parts) == expected


@pytest.mark.e2e
def test_native_async_file_defaults_with_timer(native_codegen: Path, tmp_path: Path) -> None:
    example = EXAMPLES / "04-expert/21c-async-files.sl"
    source = tmp_path / example.name
    text = example.read_text(encoding="utf-8")
    for name in ("first", "second"):
        text = text.replace(f"/tmp/sigil-example-{name}.txt", str(tmp_path / f"{name}.txt"))
    source.write_text(text, encoding="utf-8")
    parts = RuntimeParts(async_runtime=True, event_loop=True, files=True, environment=True, optimize=True)
    assert native_output(native_codegen, tmp_path, source, parts) == "4\nolá\nIsDirectory\n"


def native_output(native_codegen: Path, tmp_path: Path, source: Path, parts: RuntimeParts, exit_code: int = 0) -> str:
    obj = tmp_path / "program.o"
    result = subprocess.run(
        [native_codegen, "compile-object", source, obj],
        env=os.environ | {"PATH": ""},
        text=True,
        capture_output=True,
        timeout=20,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    executable = tmp_path / "program"
    assert compiler.link_program(obj, executable, tmp_path, LinkOptions(), parts, sanitize=True)
    run = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (run.returncode, run.stderr) == (exit_code, "")
    return run.stdout
