from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_executes_record_default_and_field_read(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Point:
    x: int32
    y: int32 = 7

fn main() -> int32:
    let point: Point = Point { x: 5 }
    return point.y
""",
    )

    assert result.returncode == 7, result.stderr


def test_native_compiler_executes_generic_record_equality(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Box[T]:
    value: T

fn main() -> int32:
    let left: Box[int32] = Box[int32] { value: 3 }
    let right: Box[int32] = Box[int32] { value: 3 }
    if left == right:
        return left.value
    return 0
""",
    )

    assert result.returncode == 3, result.stderr


def test_native_compiler_hashes_equal_record_keys_identically(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Point:
    x: int32

fn main() -> int32:
    let values: map[Point, int32] = {Point { x: 3 }: 42}
    let same: Point = Point { x: 3 }
    return values.get(same, 0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compares_unequal_records_and_supports_not_equal(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Pair:
    left: int32
    right: int32

fn main() -> int32:
    let first = Pair { left: 1, right: 2 }
    let second = Pair { left: 1, right: 3 }
    if first == second:
        return 1
    if first != second:
        return 42
    return 2
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_nested_record_field_access(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Inner:
    value: int32

record Outer:
    inner: Inner

fn main() -> int32:
    let outer: Outer = Outer { inner: Inner { value: 11 } }
    return outer.inner.value
""",
    )

    assert result.returncode == 11, result.stderr


def test_native_record_collection_field_is_copied_and_frozen(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Holder:
    values: list[int32]

fn main() -> int32:
    let source: list[int32] = [1]
    let holder: Holder = Holder { values: source }
    source.append(2)
    print(holder.values.len())
    let alias: list[int32] = holder.values
    alias.append(3)
    return 0
""",
        capture_native_output=True,
    )

    # The program is built and runs, and appending to the frozen list through an alias traps.
    assert result.returncode < 0, result.stderr


def test_native_record_collection_equality_is_structural(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Holder:
    values: list[int32]

fn main() -> int32:
    let left: Holder = Holder { values: [1, 2] }
    let right: Holder = Holder { values: [1, 2] }
    if left == right:
        return 42
    return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_record_nested_collection_isolated(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Holder:
    values: list[list[int32]]

fn main() -> int32:
    let inner: list[int32] = [1]
    let source: list[list[int32]] = [inner]
    let holder: Holder = Holder { values: source }
    inner.append(2)
    print(holder.values.get(0).len())
    return 0
""",
        capture_native_output=True,
    )

    assert (result.returncode, result.stdout) == (0, "1\n"), result.stderr


def test_native_record_reads_field_through_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Sized:
    length: int32

record Dimensions:
    length: int32

fn read(value: Sized) -> int32:
    return value.length

fn main() -> int32:
    return read(Dimensions { length: 9 })
""",
    )

    assert result.returncode == 9, result.stderr


def test_native_record_protocol_field_write_traps(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Sized:
    length: int32

record Dimensions:
    length: int32

fn write(value: Sized) -> int32:
    value.length = 3
    return 0

fn main() -> int32:
    return write(Dimensions { length: 9 })
""",
    )

    assert result.returncode != 0


def test_native_generic_record_reads_field_through_generic_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Boxed[T]:
    value: T

record Holder[T]:
    value: T

fn read(value: Boxed[int32]) -> int32:
    return value.value

fn main() -> int32:
    return read(Holder { value: 12 })
""",
    )

    assert result.returncode == 12, result.stderr


def test_native_record_protocol_box_releases_managed_fields(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Named:
    name: string

record Person:
    name: string

fn read(value: Named) -> int32:
    return int32(len(value.name))

fn main() -> int32:
    return read(Person { name: 'sigil' })
""",
    )

    assert result.returncode == 5, result.stderr


def test_protocol_binding_releases_boxed_record_and_managed_fields(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Named:
    name: string

record Item:
    name: string

fn read(label: string) -> int32:
    let item: Item = Item { name: label }
    let value: Named = item
    return int32(len(value.name))

fn main() -> None:
    let label: string = input()
    print(read(label))
""",
        "5\n",
        input_data="owned\n",
    )


def test_native_record_optional_collection_copy_handles_none(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Holder:
    values: Option[list[int32]]

fn main() -> int32:
    let holder: Holder = Holder { values: None }
    return 0
""",
    )

    assert result.returncode == 0, result.stderr


def test_native_generic_record_protocol_associated_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Producer:
    type Item
    value: Item

record Box[T]:
    value: T

fn read(value: Producer[Item=int32]) -> int32:
    return value.value

fn main() -> int32:
    return read(Box { value: 13 })
""",
    )

    assert result.returncode == 13, result.stderr


def test_native_generic_record_hashes_map_keys(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Key[T]:
    value: T

fn main() -> int32:
    let values: map[Key[int32], int32] = {Key { value: 1 }: 10}
    values.set(Key { value: 1 }, 20)
    let unique: set[Key[int32]] = {Key { value: 1 }, Key { value: 1 }}
    return values.get(Key { value: 1 }, 0) + int32(len(unique))
""",
    )

    assert result.returncode == 21, result.stderr


def test_record_fields_run_in_source_order(tmp_path) -> None:
    run_asan(
        tmp_path,
        """effect Source:
    fn next(n: int32) -> int32:
        ...
record Item:
    first: int32
    second: string
    third: int32 = number(9)
fn number(n: int32) -> int32:
    print(n)
    return n
fn text(n: int32) -> string:
    print(n)
    return `t{n}`
fn effectful() -> Item & {Source}:
    return Item { second: text(3), first: perform Source.next(4) }
fn show(item: Item) -> None:
    print(`{item.first} {item.second} {item.third}`)
    return None
fn main() -> None:
    let plain = Item { second: text(1), first: number(2) }
    show(plain)
    let handled: Item = handle effectful():
        effect Source.next(n):
            print(n)
            return resume n
    show(handled)
""",
        "1\n2\n9\n2 t1 9\n3\n4\n9\n4 t3 9\n",
    )


# Coverage program: docs/examples/02-intermediate/15-records.sl
def test_native_compiler_executes_records_used_before_their_declaration(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let point = Point { x: 2 }

record Outer:
    inner: Inner = Inner { x: 3 }

record Inner:
    x: int32

fn make() -> Point:
    return Point { x: 4 }

record Point:
    x: int32

fn main() -> int32:
    let outer = Outer {}
    return point.x * 100 + outer.inner.x * 10 + make().x
""",
    )

    assert result.returncode == 234, result.stderr


# Coverage: docs/examples/03-advanced/16-protocols.sl
def test_borrowed_records_boxed_as_protocol_values_are_released(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Named:
    name: string

record Person:
    name: string
    age: int32

fn show(value: Named) -> string:
    return value.name

fn main() -> None:
    let person = Person { name: `Ana`, age: 1 }
    print(show(person))
    let items: list[Named] = [person]
    let unique: set[Named] = {person, person}
    let lookup: map[string, Named] = {`k`: person}
    let fixed: array[Named, 1] = ![person]
    print(len(items) + len(unique) + len(lookup) + len(fixed))
""",
        "Ana\n4\n",
    )


_SPECIALIZED_BOXING = """protocol Named:
    name: string

record Person:
    name: string

class User:
    name: string = 'x'

fn show(value: Named) -> int32:
    return int32(len(value.name))

fn count[T: Named](value: T) -> int32:
    let named: Named = value
    let unique: set[Named] = {value, named}
    let lookup: map[string, Named] = {`k`: value}
    let items: list[Named] = [value]
    let fixed: array[Named, 2] = ![value, value]
    return show(value) + show(value) + int32(len(unique)) + int32(len(lookup)) + int32(len(items)) + int32(len(fixed))

fn main() -> None:
    let user = User()
    let person = Person { name: `Ana` }
"""


# Coverage: docs/examples/03-advanced/16-protocols.sl
@pytest.mark.parametrize(
    ("calls", "expected"),
    [
        ("    print(count(user))\n    print(count(person))\n    print(count(user))\n", "7\n11\n7\n"),
        ("    print(count(person))\n    print(count(user))\n    print(count(person))\n", "11\n7\n11\n"),
    ],
    ids=["class-first", "record-first"],
)
def test_generic_specializations_box_records_and_borrow_classes(tmp_path: Path, calls: str, expected: str) -> None:
    run_with_asan(tmp_path, f"{_SPECIALIZED_BOXING}{calls}    print(user.name)\n", f"{expected}x\n")


def test_record_and_class_values_convert_to_optional_protocols(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Named:
    fn name(self) -> string:
        ...

class Person:
    pub label: string

    fn new(label: string):
        self.label = label

    fn name(self) -> string:
        return self.label

record Tag:
    label: string

protocol Labeled:
    label: string

fn show(value: Option[Named]) -> string:
    return match value:
        None => 'none'
        n: Named => n.name()

fn show_tag(value: Option[Labeled]) -> string:
    return match value:
        None => 'none'
        t: Labeled => t.label

fn main() -> None:
    let p: Option[Named] = Person('direct')
    print(show(p))
    print(show(Person('arg')))
    print(show_tag(Tag { label: `arg {1}` }))
    let q: Option[Labeled] = None
    print(show_tag(q))
    q := Tag { label: `later {2}` }
    print(show_tag(q))
""",
        "direct\narg\narg 1\nnone\nlater 2\n",
    )
