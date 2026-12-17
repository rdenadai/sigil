from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_wraps_junction_literal_in_option(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let wrapped: Option[any[int32]] = any(1)
    let raw: any[int32] = any(1)
    let expected: Option[any[int32]] = raw
    print(wrapped == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_rejects_unlowerable_junction_inside_option(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let raw: any[int32] = any(1)
    let source: Option[any[int32]] = raw
    let widened: Option[any[int64]] = source
""",
    )

    assert result.returncode != 0
    assert "Cannot assign Option[any[int32]] to Option[any[int64]]" in result.stderr


@E2E_SKIP
def test_native_compiler_widens_nested_option_numeric_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let present: Option[int32] = int32(1)
    let missing: Option[int32] = None
    let narrow: all[Option[int32]] = all(present, missing)
    let widened: any[all[Option[int64]]] = any(narrow)
    let expected: Option[int64] = int64(1)
    let reference: all[Option[int64]] = all(expected, expected)
    let other: any[all[Option[int64]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, true, false, false))\n"


@E2E_SKIP
def test_native_compiler_widens_doubly_nested_option_numeric_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let present: Option[Option[int32]] = int32(2)
    let missing: Option[Option[int32]] = None
    let narrow: all[Option[Option[int32]]] = all(present, missing)
    let widened: any[all[Option[Option[int64]]]] = any(narrow)
    print(widened == widened)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_widens_doubly_nested_option_members_to_complex(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let present: Option[Option[int32]] = int32(2)
    let missing: Option[Option[int32]] = None
    let narrow: all[Option[Option[int32]]] = all(present, missing)
    let widened: any[all[Option[Option[complex]]]] = any(narrow)
    let expected: Option[Option[complex]] = complex(2.0, 0.0)
    let reference: all[Option[Option[complex]]] = all(expected, expected)
    let other: any[all[Option[Option[complex]]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, true, false, false))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_option_members_to_complex(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let present: Option[int32] = int32(2)
    let missing: Option[int32] = None
    let narrow: all[Option[int32]] = all(present, missing)
    let widened: any[all[Option[complex]]] = any(narrow)
    let expected: Option[complex] = complex(2.0, 0.0)
    let reference: all[Option[complex]] = all(expected, expected)
    let other: any[all[Option[complex]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, true, false, false))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_option_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn make() -> any[all[Option[Base]]]:
    let present: Option[Derived] = Derived()
    let missing: Option[Derived] = None
    let inner: all[Option[Derived]] = all(present, missing)
    return any(inner)

fn main() -> None:
    let result: any[all[Option[Base]]] = make()
    print(result == result)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_optional_nongeneric_child_to_generic_base(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

class Child(Base[int32]):
    fn new(stored: int32):
        super(stored)

fn main() -> None:
    let present: Option[Child] = Child(7)
    let missing: Option[Child] = None
    let narrow: all[Option[Child]] = all(present, missing)
    let widened: any[all[Option[Base[int32]]]] = any(narrow)
    print(widened == widened)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_converts_direct_option_class_junction_members_to_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn value(self) -> int32

class Box:
    pub fn value(self) -> int32:
        return 42

fn make() -> Option[Box]:
    return Box()

fn main() -> None:
    let present: Option[Box] = Box()
    let missing: Option[Box] = None
    let values: any[Option[HasValue]] = any(present, missing)
    print(values == values)
    let owned: any[Option[HasValue]] = any(make())
    print(owned == owned)
    let nested: Option[Option[Box]] = Box()
    let nested_values: any[Option[Option[HasValue]]] = any(nested)
    print(nested_values == nested_values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false, false, true)\nany(true)\nany(true)\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_option_class_to_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn value(self) -> int32

class Box:
    pub fn value(self) -> int32:
        return 42

fn make() -> any[all[Option[HasValue]]]:
    let present: Option[Box] = Box()
    let missing: Option[Box] = None
    let inner: all[Option[Box]] = all(present, missing)
    return any(inner)

fn main() -> None:
    let values: any[all[Option[HasValue]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_doubly_nested_option_class_to_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn value(self) -> int32

class Box:
    pub fn value(self) -> int32:
        return 42

fn make() -> any[all[Option[Option[HasValue]]]]:
    let present: Option[Option[Box]] = Box()
    let missing: Option[Option[Box]] = None
    let inner: all[Option[Option[Box]]] = all(present, missing)
    return any(inner)

fn main() -> None:
    let values: any[all[Option[Option[HasValue]]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_doubly_nested_option_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn make() -> any[all[Option[Option[Base]]]]:
    let present: Option[Option[Derived]] = Derived()
    let missing: Option[Option[Derived]] = None
    let inner: all[Option[Option[Derived]]] = all(present, missing)
    return any(inner)

fn main() -> None:
    let values: any[all[Option[Option[Base]]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_option_generic_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

class Child[U](Base[U]):
    fn new(stored: U):
        super(stored)

fn make() -> any[all[Option[Base[int32]]]]:
    let present: Option[Child[int32]] = Child[int32](7)
    let missing: Option[Child[int32]] = None
    let inner: all[Option[Child[int32]]] = all(present, missing)
    return any(inner)

fn main() -> None:
    let values: any[all[Option[Base[int32]]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"
