from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_executes_specialized_generic_functions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn identity[T](value: T) -> T:
    return value

fn pair[T](left: T, right: T) -> T:
    return left

fn main() -> int32:
    let first: int32 = identity(41)
    return pair(first, 1)
""",
    )

    assert result.returncode == 41, result.stderr


def test_native_compiler_prints_specialized_types(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn show[T](value: T) -> None:
    print(value)
    print(...(value,))
    print(...(), ...(value,))
    return None
fn main() -> None:
    show(byte(255))
    show(c'é')
    show(int8(-1))
    show('text')
    show([1, 2])
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == ("255\n" * 3 + "é\n" * 3 + "-1\n" * 3 + "text\n" * 3 + "[1, 2]\n" * 3)


def test_native_compiler_executes_specialized_generic_class_field_read(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

fn main() -> int32:
    let box: Box[int32] = Box[int32](42)
    return box.value
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_runs_generic_calls_with_inline_lambdas(tmp_path: Path) -> None:
    # docs/examples/03-advanced/20-generics.sl
    result = run_program(
        tmp_path,
        """fn apply[T](x: T, f: Callable[T, int32]) -> int32:
    return f(x)

fn apply_first[T](f: Callable[T, int32], x: T) -> int32:
    return f(x)

fn twice[T](x: T, f: Callable[T, T]) -> T:
    return f(f(x))

fn main() -> None:
    print(apply('ab', lambda s: string -> int32 => len(s)))
    print(apply('abc', lambda s => len(s)))
    print(apply_first(lambda s => len(s), 'abcd'))
    print(twice(3, lambda v => v * 2))
    print(twice(2, lambda v: int32 -> int32 => v + 1))
    print(twice('x', lambda v: string -> string => v))
""",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n3\n4\n12\n4\nx\n"
