from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_retypes_ternary_junction_branches(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let source: any[int32] = any(1)
    let widened: any[int64] = true ? source : any(int64(2))
    let expected: any[int64] = any(int64(1))
    print(widened == expected)
    let other: any[int64] = false ? any(int64(2)) : source
    print(other == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true)\nany(true)\n"


@E2E_SKIP
def test_native_compiler_widens_numeric_members_in_nested_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let narrow: all[int8] = all(int8(-2), int8(3))
    let widened: any[all[int32]] = any(narrow)
    print(widened + int32(1))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(-1, 4))\n"


@E2E_SKIP
def test_native_compiler_retypes_nongeneric_child_to_generic_base(tmp_path: Path) -> None:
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
    let narrow: all[Child] = all(Child(7))
    let widened: any[all[Base[int32]]] = any(narrow)
    print(widened == widened)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_numeric_members_to_float_and_complex(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let narrow: all[int8] = all(int8(-2), int8(3))
    let floats: any[all[float64]] = any(narrow)
    print(floats + float64(0.5))
    let complex_values: any[all[complex]] = any(narrow)
    print(complex_values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(-1.5, 3.5))\nany(all(-2+0i, 3+0i))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn main() -> None:
    let inner: all[Derived] = all(Derived())
    let outer: any[all[Base]] = any(inner)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(2))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_generic_subclass_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

    pub fn value() -> int32:
        return 1

class Child[U](Base[U]):
    fn new(stored: U):
        super(stored)

    override pub fn value() -> int32:
        return 42

fn main() -> None:
    let inner: all[Child[int32]] = all(Child[int32](7))
    let outer: any[all[Base[int32]]] = any(inner)
    print(outer.value())
    print(outer == outer)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(42))\nany(all(true))\n"


@E2E_SKIP
def test_native_compiler_retypes_imported_nested_generic_subclass(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        """export class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

    pub fn value() -> int32:
        return 1
""",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        """from base import Base

export class Child[U](Base[U]):
    fn new(stored: U):
        super(stored)

    override pub fn value() -> int32:
        return 42
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """from base import Base
from child import Child

fn main() -> None:
    let inner: all[Child[int32]] = all(Child[int32](7))
    let outer: any[all[Base[int32]]] = any(inner)
    print(outer.value())
    print(outer == outer)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(42))\nany(all(true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_protocol_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn current(self) -> int32

class Counter:
    pub fn current(self) -> int32:
        return 7

fn main() -> None:
    let inner: all[Counter] = all(Counter())
    let outer: any[all[HasValue]] = any(inner)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(7))\n"


@E2E_SKIP
def test_native_compiler_uses_declared_junction_type_in_ternary_branches(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = true ? any() : any(1)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any()\n"


@E2E_SKIP
def test_native_compiler_coerces_members_to_annotated_junction_types(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let values: any[int32] = any(byte(1), 2)
    let incremented: any[int32] = increment(values)
    print(values)
    print(incremented)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany(2, 3)\n"
