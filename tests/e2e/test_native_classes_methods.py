from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_executes_inherited_override_and_super(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    value: int32 = 40

    fn current() -> int32:
        return self.value

class Child(Base):
    override fn current() -> int32:
        return super.current() + 2

fn main() -> int32:
    let child: Child = Child()
    return child.current()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_static_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Math:
    static fn answer() -> int32:
        return 42

fn main() -> int32:
    return Math.answer()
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


def test_native_compiler_returns_callable_class_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

class Factory:
    operation: Callable[int32, int32] = increment

    fn get() -> Callable[int32, int32]:
        return self.operation

fn main() -> int32:
    let factory: Factory = Factory()
    let operation: Callable[int32, int32] = factory.get()
    return operation(41)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_rejects_lambda_capturing_class_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: int32 = 41

    fn operation() -> Callable[int32]:
        return lambda => self.value

fn main() -> int32:
    let box: Box = Box()
    let operation: Callable[int32] = box.operation()
    return operation()
""",
    )

    assert result.returncode == 1
    assert "uncollectable cycle" in result.stderr


def test_native_compiler_rejects_lambda_capturing_receiver_alias(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: int32 = 41

    fn operation() -> Callable[int32]:
        let alias: Box = self
        return lambda => alias.value

fn main() -> int32:
    let box: Box = Box()
    let operation: Callable[int32] = box.operation()
    return operation()
""",
    )

    assert result.returncode == 1
    assert "uncollectable cycle" in result.stderr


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


def test_native_compiler_executes_parameterized_inherited_method_and_constructor(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    value: T

    fn new(value: T):
        self.value = value

    fn get() -> T:
        return self.value

class Child[U](Base[U]):
    fn new(value: U):
        super(value)

fn main() -> int32:
    let child: Child[int32] = Child[int32](42)
    return child.get()
""",
    )

    assert result.returncode == 42, result.stderr
