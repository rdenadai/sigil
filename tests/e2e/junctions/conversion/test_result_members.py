from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_widens_nested_result_numeric_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let ok: Result[int32, int32] = Ok(int32(2))
    let err: Result[int32, int32] = Err(int32(3))
    let narrow: all[Result[int32, int32]] = all(ok, err)
    let widened: any[all[Result[int64, int64]]] = any(narrow)
    let expected_ok: Result[int64, int64] = Ok(int64(2))
    let expected_err: Result[int64, int64] = Err(int64(3))
    let reference: all[Result[int64, int64]] = all(expected_ok, expected_err)
    let other: any[all[Result[int64, int64]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_result_to_complex(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let ok: Result[int32, string] = Ok(int32(2))
    let err: Result[int32, string] = Err('bad')
    let narrow: all[Result[int32, string]] = all(ok, err)
    let widened: any[all[Result[complex, string]]] = any(narrow)
    let expected_ok: Result[complex, string] = Ok(complex(2.0, 0.0))
    let reference: all[Result[complex, string]] = all(expected_ok)
    let other: any[all[Result[complex, string]]] = any(reference)
    print(widened == other)
    print(widened == widened)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false))\nany(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_result_with_unchanged_error(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let ok: Result[int32, string] = Ok(int32(2))
    let err: Result[int32, string] = Err('bad')
    let narrow: all[Result[int32, string]] = all(ok, err)
    let widened: any[all[Result[int64, string]]] = any(narrow)
    let expected_ok: Result[int64, string] = Ok(int64(2))
    let expected_err: Result[int64, string] = Err('bad')
    let reference: all[Result[int64, string]] = all(expected_ok, expected_err)
    let other: any[all[Result[int64, string]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_result_with_unchanged_success(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let ok: Result[string, int32] = Ok('good')
    let err: Result[string, int32] = Err(int32(3))
    let narrow: all[Result[string, int32]] = all(ok, err)
    let widened: any[all[Result[string, int64]]] = any(narrow)
    let expected_ok: Result[string, int64] = Ok('good')
    let expected_err: Result[string, int64] = Err(int64(3))
    let reference: all[Result[string, int64]] = all(expected_ok, expected_err)
    let other: any[all[Result[string, int64]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_result_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn make() -> any[all[Result[Base, int64]]]:
    let ok: Result[Derived, int32] = Ok(Derived())
    let err: Result[Derived, int32] = Err(int32(3))
    let inner: all[Result[Derived, int32]] = all(ok, err)
    return any(inner)

fn main() -> None:
    let values: any[all[Result[Base, int64]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_result_class_to_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn current(self) -> int32

class Counter:
    pub fn current(self) -> int32:
        return 7

fn make() -> any[all[Result[HasValue, int64]]]:
    let ok: Result[Counter, int32] = Ok(Counter())
    let err: Result[Counter, int32] = Err(int32(3))
    let inner: all[Result[Counter, int32]] = all(ok, err)
    return any(inner)

fn main() -> None:
    let values: any[all[Result[HasValue, int64]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_constructs_result_with_absent_protocol_option(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn current(self) -> int32

fn main() -> None:
    let absent: Result[Option[HasValue], int64] = Ok(None)
    print(absent == absent)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_result_option_class_to_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn current(self) -> int32

class Counter:
    pub fn current(self) -> int32:
        return 7

fn make() -> any[all[Result[Option[HasValue], int64]]]:
    let present: Result[Option[Counter], int32] = Ok(Counter())
    let absent: Result[Option[Counter], int32] = Ok(None)
    let failed: Result[Option[Counter], int32] = Err(int32(3))
    let inner: all[Result[Option[Counter], int32]] = all(present, absent, failed)
    return any(inner)

fn main() -> None:
    let values: any[all[Result[Option[HasValue], int64]]] = make()
    let absent: Result[Option[HasValue], int64] = Ok(None)
    let failed: Result[Option[HasValue], int64] = Err(int64(3))
    let reference: all[Result[Option[HasValue], int64]] = all(absent, failed)
    let expected: any[all[Result[Option[HasValue], int64]]] = any(reference)
    print(values == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(false, false, true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_result_double_option_class_to_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn current(self) -> int32

class Counter:
    pub fn current(self) -> int32:
        return 7

fn make() -> any[all[Result[Option[Option[HasValue]], int64]]]:
    let present: Result[Option[Option[Counter]], int32] = Ok(Counter())
    let absent: Result[Option[Option[Counter]], int32] = Ok(None)
    let failed: Result[Option[Option[Counter]], int32] = Err(int32(3))
    let inner: all[Result[Option[Option[Counter]], int32]] = all(present, absent, failed)
    return any(inner)

fn main() -> None:
    let values: any[all[Result[Option[Option[HasValue]], int64]]] = make()
    let absent: Result[Option[Option[HasValue]], int64] = Ok(None)
    let failed: Result[Option[Option[HasValue]], int64] = Err(int64(3))
    let reference: all[Result[Option[Option[HasValue]], int64]] = all(absent, failed)
    let expected: any[all[Result[Option[Option[HasValue]], int64]]] = any(reference)
    print(values == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(false, false, true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_result_option_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn make() -> any[all[Result[Option[Base], int64]]]:
    let present: Result[Option[Derived], int32] = Ok(Derived())
    let absent: Result[Option[Derived], int32] = Ok(None)
    let failed: Result[Option[Derived], int32] = Err(int32(3))
    let inner: all[Result[Option[Derived], int32]] = all(present, absent, failed)
    return any(inner)

fn main() -> None:
    let values: any[all[Result[Option[Base], int64]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, false, true, false, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_result_generic_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

class Child[U](Base[U]):
    fn new(stored: U):
        super(stored)

fn make() -> any[all[Result[Base[int32], int64]]]:
    let ok: Result[Child[int32], int32] = Ok(Child[int32](7))
    let err: Result[Child[int32], int32] = Err(int32(3))
    let inner: all[Result[Child[int32], int32]] = all(ok, err)
    return any(inner)

fn main() -> None:
    let values: any[all[Result[Base[int32], int64]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_result_option_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let some: Result[Option[int32], string] = Ok(int32(2))
    let absent: Result[Option[int32], string] = Ok(None)
    let failed: Result[Option[int32], string] = Err('bad')
    let narrow: all[Result[Option[int32], string]] = all(some, absent, failed)
    let widened: any[all[Result[Option[int64], string]]] = any(narrow)
    let expected_some: Result[Option[int64], string] = Ok(int64(2))
    let expected_absent: Result[Option[int64], string] = Ok(None)
    let expected_failed: Result[Option[int64], string] = Err('bad')
    let reference: all[Result[Option[int64], string]] = all(expected_some, expected_absent, expected_failed)
    let other: any[all[Result[Option[int64], string]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, false, true, false, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_result_option_to_complex(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let some: Result[Option[int32], string] = Ok(int32(2))
    let absent: Result[Option[int32], string] = Ok(None)
    let failed: Result[Option[int32], string] = Err('bad')
    let narrow: all[Result[Option[int32], string]] = all(some, absent, failed)
    let widened: any[all[Result[Option[complex], string]]] = any(narrow)
    let expected_some: Result[Option[complex], string] = Ok(complex(2.0, 0.0))
    let expected_absent: Result[Option[complex], string] = Ok(None)
    let reference: all[Result[Option[complex], string]] = all(expected_some, expected_absent)
    let other: any[all[Result[Option[complex], string]]] = any(reference)
    print(widened == other)
    print(widened == widened)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "any(all(true, false, false, true, false, false))\n"
        "any(all(true, false, false, false, true, false, false, false, true))\n"
    )


@E2E_SKIP
def test_native_compiler_converts_direct_result_class_junction_members_to_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn value(self) -> int32

class Box:
    pub fn value(self) -> int32:
        return 42

fn make() -> Result[Box, int32]:
    return Ok(Box())

fn read(item: Result[HasValue, int32]) -> int32:
    return match item:
        Ok(value) => value.value()
        Err(error) => error
        _ => 0

fn main() -> None:
    let present: Result[Box, int32] = Ok(Box())
    let missing: Result[Box, int32] = Err(7)
    let values: any[Result[HasValue, int32]] = any(present, missing)
    print(values == values)
    print(read(values))
    let owned: any[Result[HasValue, int32]] = any(make())
    print(owned == owned)
    let optional: Result[Option[Box], int32] = Ok(Box())
    let optional_values: any[Result[Option[HasValue], int32]] = any(optional)
    print(optional_values == optional_values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false, false, true)\nany(42, 7)\nany(true)\nany(true)\n"
