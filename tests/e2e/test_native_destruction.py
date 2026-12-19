from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_stores_option_constructor_parameter(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: Option[int32]

    fn new(value: Option[int32]):
        self.value = value

fn main() -> None:
    let box: Box = Box(None)
""",
    )

    assert result.returncode == 0, result.stderr


def test_native_compiler_replaces_option_class_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Item:
    value: int32

    fn new(value: int32):
        self.value = value

class Box:
    item: Option[Item]

    fn new(item: Option[Item]):
        self.item = item

fn main() -> int32:
    let box: Box = Box(None)
    box.item := Item(42)
    return 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_releases_option_alias_and_none_safely(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Item:
    value: int32

    fn new(value: int32):
        self.value = value

fn clear(value: Option[Item]) -> int32:
    value := None
    return 0

fn main() -> None:
    let item: Item = Item(42)
    let first: Option[Item] = item
    let second: Option[Item] = first
    let ignored: int32 = clear(second)
""",
    )

    assert result.returncode == 0, result.stderr


def test_native_compiler_releases_managed_class_fields(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Owner:
    values: list[int32]

    fn new(values: list[int32]):
        self.values = values

fn main() -> None:
    let owner: Owner = Owner([1, 2, 3])
""",
    )

    assert result.returncode == 0, result.stderr


def test_native_compiler_releases_inherited_managed_fields(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    values: list[int32]

    fn new(values: list[int32]):
        self.values = values

class Child(Base):
    fn new():
        super([1, 2, 3])
        let values: list[int32] = self.values
        let first: int32 = values.get(0)
        let _ignored: int32 = first

fn main() -> None:
    let child: Child = Child()
""",
    )

    assert result.returncode == 0, result.stderr


def test_native_compiler_releases_option_class_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Item:
    value: int32

    fn new(value: int32):
        self.value = value

class Holder:
    item: Option[Item]

    fn new():
        self.item = Item(42)

fn main() -> None:
    let holder: Holder = Holder()
    let _ignored: int32 = 0
""",
    )

    assert result.returncode == 0, result.stderr


def test_expression_statements_drop_their_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Pair:
    first: int32

fn run() -> None:
    let name = `a{1}`
    3
    None
    name
    name == 'b'
    1 < 2 < 3
    -len(name)
    [name, `c{1}`]
    {'k': name}
    (name, [name])
    Pair { first: 1 }
    `d{name}`
    lambda x: int32 -> string => name
    any(name, `e{1}`)
    let either: Union[int32, string] = name
    either is string
    print(name)

fn main() -> None:
    run()
    run()
""",
        "a1\na1\n",
    )


def test_expression_statements_that_perform_drop_their_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn get(value: int32) -> int32:
        ...

fn work() -> int32 & {Ask}:
    let name = `a{1}`
    name
    1 + perform Ask.get(1)
    `{name}{perform Ask.get(2)}`
    [perform Ask.get(3)]
    return 4

fn run() -> None:
    let result = handle work():
        effect Ask.get(value):
            print(value)
            `b{value}`
            return resume value
    print(result)

fn main() -> None:
    run()
    run()
""",
        "1\n2\n3\n4\n" * 2,
    )
