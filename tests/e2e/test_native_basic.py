from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_executes_arithmetic_and_conditionals(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn answer(value: int32) -> int32:
    if value == 42:
        return value
    else:
        return 0

fn main() -> int32:
    return answer(42)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_float_comparison(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let value: float32 = 84.0 / 2.0
    if value == 42.0:
        return 42
    else:
        return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_passes_named_function_to_hof(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn apply(operation: Callable[int32, int32]) -> int32:
    return operation(41)

fn increment(value: int32) -> int32:
    return value + 1

fn main() -> int32:
    return apply(increment)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_passes_captured_closure_to_hof(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn apply(operation: Callable[int32, int32]) -> int32:
    return operation(41)

fn main() -> int32:
    let offset: int32 = 1
    let operation: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
    return apply(operation)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_captured_lambda_and_callable(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let offset: int32 = 1
    let adjust: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
    return adjust(41)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_reuses_returned_captured_closure(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make(offset: int32) -> Callable[int32, int32]:
    let operation: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
    return operation

fn main() -> int32:
    let operation: Callable[int32, int32] = make(1)
    let first: int32 = operation(41)
    let second: int32 = operation(40)
    return first + second - 83
""",
    )

    assert result.returncode == 0, result.stderr


def test_native_compiler_executes_lambda_capturing_callable_parameter(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn apply(operation: Callable[int32, int32]) -> int32:
    let wrapper: Callable[int32, int32] = lambda item: int32 -> int32 => operation(item)
    return wrapper(41)

fn increment(value: int32) -> int32:
    return value + 1

fn main() -> int32:
    return apply(increment)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_direct_returned_capturing_lambda(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make(offset: int32) -> Callable[int32, int32]:
    return lambda value: int32 -> int32 => value + offset

fn main() -> int32:
    let operation: Callable[int32, int32] = make(1)
    return operation(41)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_nested_capturing_lambda(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make(offset: int32) -> Callable[int32, Callable[int32, int32]]:
    return lambda value: int32 => (lambda item: int32 -> int32 => item + value + offset)

fn main() -> int32:
    let outer: Callable[int32, Callable[int32, int32]] = make(1)
    let inner: Callable[int32, int32] = outer(40)
    return inner(1)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_bool_list_access(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let flags: list[bool] = [true]
    if flags.get(0):
        return 42
    else:
        return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_float32_list_growth(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: list[float32] = [1.0]
    values.append(41.0)
    if values.get(1) == 41.0:
        return 42
    else:
        return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_uses_bool_list_value_in_assignment_and_return(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn first(values: list[bool]) -> bool:
    return values.get(0)

fn main() -> int32:
    let flag: bool = first([true])
    if flag == true:
        return 42
    else:
        return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_managed_value_from_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Factory:
    fn values() -> list[int32]:
        let result: list[int32] = [42]
        return result

fn main() -> int32:
    let factory: Factory = Factory()
    let values: list[int32] = factory.values()
    return values.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_retains_self_return_from_non_constructor_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Value:
    value: int32 = 42

    fn same() -> Value:
        return self

fn main() -> int32:
    let value: Value = Value()
    let same: Value = value.same()
    return same.value
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_owns_managed_static_method_parameter(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Reader:
    static fn first(values: list[int32]) -> int32:
        return values.get(0)

fn main() -> int32:
    return Reader.first([42])
""",
    )

    assert result.returncode == 42, result.stderr
