from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_local_function_captures_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let base: int32 = 10
    fn add(value: int32) -> int32:
        return value + base
    return add(2)
""",
    )

    assert result.returncode == 12, result.stderr


def test_native_local_function_recurses(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    fn countdown(n: int32) -> int32:
        if n == 0:
            return 0
        return countdown(n - 1)
    return countdown(5)
""",
    )

    assert result.returncode == 0, result.stderr


def test_native_local_generic_function(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    fn identity[T](value: T) -> T:
        return value
    return identity(42)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_local_generic_function_has_multiple_specializations(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    fn identity[T](value: T) -> T:
        return value
    print(identity[string]('ok'))
    return identity(42)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_local_generic_function_captures_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let prefix: string = 'value'
    fn show[T](value: T) -> None:
        print(prefix)
    show(1)
    return 0
""",
    )

    assert result.returncode == 0, result.stderr


def test_native_same_named_local_generics_use_distinct_functions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    if true:
        fn identity[T](value: T) -> T:
            return value
        let first: int32 = identity(41)
        return first
    fn identity[T](value: T) -> T:
        return value
    return identity(42)
""",
    )

    assert result.returncode == 41, result.stderr
