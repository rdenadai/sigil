from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_accepts_named_managed_temporary_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn pair(left: int32, right: int32) -> int32:
    return left + right

fn main() -> int32:
    return pair(right=2, left=40)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_preserves_named_managed_identifier_argument(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn first(values: list[int32]) -> int32:
    return values.get(0)

fn main() -> int32:
    let values: list[int32] = [42]
    return first(values=values)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_walrus_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let value: int32 = 1
    let result: int32 = (value := 41)
    return result
""",
    )

    assert result.returncode == 41, result.stderr


def test_native_compiler_compounds_option_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let value: Option[int32] = 2
    value += 40
    return 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_traps_compound_option_none(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let value: Option[int32] = None
    value += 1
    return 0
""",
    )

    assert result.returncode != 0


def test_native_compiler_checks_unsigned_byte_compound_overflow(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: byte = byte(255)
    value += byte(1)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert result.stderr == ""


def test_native_compiler_shifts_unsigned_byte_compound_right(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: byte = byte(128)
    value >>= byte(1)
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "64\n"


def test_native_compiler_compounds_option_field_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: Option[int32]

    fn new():
        self.value = 2

    fn increment() -> int32:
        self.value += 40
        return 42

fn main() -> int32:
    let counter: Counter = Counter()
    return counter.increment()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_retains_managed_field_read_in_local(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    values: list[int32]

    fn new(values: list[int32]):
        self.values = values

    fn read() -> int32:
        let copy: list[int32] = self.values
        return copy.get(0)

fn main() -> int32:
    let box: Box = Box([42])
    return box.read()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_preserves_managed_walrus_alias(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let first: list[int32] = [7]
    let second: list[int32] = (first := [42])
    first := [1]
    return second.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_option_compound_expression(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let value: Option[int32] = 1
    let result: Option[int32] = (value += 1)
    return 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_union_reassignment_releases_the_replaced_value(tmp_path) -> None:
    run_asan(
        tmp_path,
        """fn main() -> None:
    let value: Union[string, list[int32], int32] = `first {1}`
    for i in 0..3:
        value := [i]
        value := `text {i}`
    let copy: Union[string, list[int32], int32] = value
    value := copy
    value := value
    value := 3
    print('done')
""",
        "done\n",
    )


def test_native_none_bindings_run_initializers_once(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let G: None = print(9)
let (GA, GB) = (3, None)

fn take(value: None) -> int32:
    return 5

fn main() -> None:
    let x: None = print(1)
    let (a, b) = (2, x)
    let f = lambda -> int32 => take(b) + take(G)
    print(a + GA + take(GB) + f())
""",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["9", "1", "20"]


def test_fields_store_classes_as_optional_and_listed_protocols(tmp_path: Path) -> None:
    run_asan(
        tmp_path,
        """protocol Shape:
    fn sides(self) -> int32:
        ...

class Square:
    pub fn sides(self) -> int32:
        return 4

class Holder:
    pub one: Option[Shape] = None
    pub many: list[Shape] = []
    pub fn fill(self) -> None:
        self.one := Square()
        self.many := [Square(), Square()]

fn run() -> None:
    let holder = Holder()
    holder.fill()
    holder.one := Square()
    for shape in holder.many:
        print(shape.sides())

fn main() -> None:
    run()
    run()
""",
        "4\n" * 4,
    )


def test_none_joins_values_in_literals_for_every_declared_option(tmp_path: Path) -> None:
    run_asan(
        tmp_path,
        """class Holder:
    pub one: Option[string] = None
    pub many: list[Option[string]] = [None, 'a']
    pub maybe: Option[list[Option[string]]] = None
    pub fn fill(self) -> None:
        self.many := [None, `b{1}`, None]
        self.maybe := ['c', None]

fn count(values: list[Option[string]] = [None, 'd']) -> int32:
    return int32(len(values))

fn listed() -> Result[list[Option[string]], string]:
    return Ok([`e{1}`, None])

fn run() -> None:
    let holder = Holder()
    print(holder.one ?? 'none')
    print(count(holder.many))
    holder.fill()
    print(count(holder.many))
    print(count(holder.maybe ?? []))
    print(count([None, `f{2}`, 'g', None]) + count())
    match listed():
        Ok(values) => print(count(values))
        _ => print('error')

fn main() -> None:
    run()
    run()
""",
        "none\n2\n3\n2\n6\n2\n" * 2,
    )
