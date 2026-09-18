from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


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
