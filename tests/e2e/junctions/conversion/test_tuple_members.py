from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_widens_tuple_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn is_first(pair: tuple[int64, int32]) -> bool:
    return match pair:
        (number, other) if number == int64(2) => other == int32(5)
        _ => false

fn make() -> all[tuple[int64, int32]]:
    let first: tuple[int32, int32] = (int32(2), int32(5))
    let second: tuple[int32, int32] = (int32(3), int32(6))
    let narrow: all[tuple[int32, int32]] = all(first, second)
    return narrow

fn main() -> None:
    let widened: all[tuple[int64, int32]] = make()
    print(is_first(widened))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "all(true, false)\n"


@E2E_SKIP
def test_native_compiler_compares_tuple_members_structurally(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let left: all[tuple[int32, string]] = all((2, 'one'), (3, 'two'))
    let right: all[tuple[int32, string]] = all((2, 'one'), (4, 'four'))
    print(left == right)
    print(left != right)
    let nested: any[all[tuple[int32, string]]] = any(left)
    print(nested == nested)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "all(true, false, false, false)\nall(false, true, true, true)\n"
        "any(all(true, false, false, true))\n"
    )


@E2E_SKIP
def test_native_compiler_prints_tuple_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[tuple[int32, string]] = any((1, 'x'), (2, 'y'))
    print(values)
    let nested: any[all[tuple[int32, string]]] = any(all((1, 'x'), (2, 'y')))
    print(nested)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any((1, 'x'), (2, 'y'))\nany(all((1, 'x'), (2, 'y')))\n"


@E2E_SKIP
def test_native_compiler_prints_and_compares_complex_tuple_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let first: tuple[complex, float64] = (complex(1.0, 2.0), float64(3.5))
    let second: tuple[complex, float64] = (complex(4.0, 0.0), float64(7.5))
    let values: any[tuple[complex, float64]] = any(first, second)
    print(values)
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any((1+2i, 3.5), (4+0i, 7.5))\nany(true, false, false, true)\n"


@E2E_SKIP
def test_native_compiler_widens_nested_tuple_member_to_complex(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make() -> any[all[tuple[complex, string]]]:
    let member: tuple[int32, string] = (int32(2), 'one')
    let inner: all[tuple[int32, string]] = all(member)
    return any(inner)

fn main() -> None:
    let values: any[all[tuple[complex, string]]] = make()
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all((2+0i, 'one')))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_tuple_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn make() -> any[all[tuple[Base, int64]]]:
    let first: tuple[Derived, int32] = (Derived(), int32(1))
    let second: tuple[Derived, int32] = (Derived(), int32(2))
    let inner: all[tuple[Derived, int32]] = all(first, second)
    return any(inner)

fn main() -> None:
    let values: any[all[tuple[Base, int64]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_tuple_generic_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

class Child[U](Base[U]):
    fn new(stored: U):
        super(stored)

fn make() -> any[all[tuple[Base[int32], int64]]]:
    let first: tuple[Child[int32], int32] = (Child[int32](7), int32(1))
    let second: tuple[Child[int32], int32] = (Child[int32](8), int32(2))
    let inner: all[tuple[Child[int32], int32]] = all(first, second)
    return any(inner)

fn main() -> None:
    let values: any[all[tuple[Base[int32], int64]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            """let item: tuple[Child, int32] = (Child(7), int32(1))
    let narrow: all[tuple[Child, int32]] = all(item)
    let widened: any[all[tuple[Base[int32], int32]]] = any(narrow)
""",
            "any(all(true))\n",
        ),
        (
            """let ok: Result[Child, int32] = Ok(Child(7))
    let err: Result[Child, int32] = Err(int32(1))
    let narrow: all[Result[Child, int32]] = all(ok, err)
    let widened: any[all[Result[Base[int32], int32]]] = any(narrow)
""",
            "any(all(true, false, false, true))\n",
        ),
    ],
)
@E2E_SKIP
def test_native_compiler_retypes_nongeneric_child_inside_tuple_and_result(
    tmp_path: Path, body: str, expected: str
) -> None:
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
    """
        + body
        + "    print(widened == widened)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == expected


@E2E_SKIP
def test_native_compiler_widens_nested_tuple_option_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let some: Option[int32] = int32(2)
    let absent: Option[int32] = None
    let first: tuple[Option[int32], string] = (some, 'x')
    let second: tuple[Option[int32], string] = (absent, 'y')
    let narrow: all[tuple[Option[int32], string]] = all(first, second)
    let widened: any[all[tuple[Option[int64], string]]] = any(narrow)
    let expected_some: Option[int64] = int64(2)
    let expected_absent: Option[int64] = None
    let expected_first: tuple[Option[int64], string] = (expected_some, 'x')
    let expected_second: tuple[Option[int64], string] = (expected_absent, 'y')
    let reference: all[tuple[Option[int64], string]] = all(expected_first, expected_second)
    let other: any[all[tuple[Option[int64], string]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_tuple_option_to_complex(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let some: Option[int32] = int32(2)
    let absent: Option[int32] = None
    let first: tuple[Option[int32], int32] = (some, int32(1))
    let second: tuple[Option[int32], int32] = (absent, int32(2))
    let narrow: all[tuple[Option[int32], int32]] = all(first, second)
    let widened: any[all[tuple[Option[complex], int32]]] = any(narrow)
    let expected_some: Option[complex] = complex(2.0, 0.0)
    let expected_absent: Option[complex] = None
    let expected_first: tuple[Option[complex], int32] = (expected_some, int32(1))
    let expected_second: tuple[Option[complex], int32] = (expected_absent, int32(2))
    let reference: all[tuple[Option[complex], int32]] = all(expected_first, expected_second)
    let other: any[all[tuple[Option[complex], int32]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_flat_and_nested_tuple_strings(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make() -> all[tuple[int64, string]]:
    let first: tuple[int32, string] = (int32(2), 'one')
    let second: tuple[int32, string] = (int32(3), 'two')
    let narrow: all[tuple[int32, string]] = all(first, second)
    return narrow

fn nested() -> any[all[tuple[int64, string]]]:
    let member: tuple[int32, string] = (int32(4), 'four')
    let narrow: all[tuple[int32, string]] = all(member)
    return any(narrow)

fn main() -> None:
    let values: all[tuple[int64, string]] = make()
    let outer: any[all[tuple[int64, string]]] = nested()
    print(values)
    print(outer)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "all((2, 'one'), (3, 'two'))\nany(all((4, 'four')))\n"
