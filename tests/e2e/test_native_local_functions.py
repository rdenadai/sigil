from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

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


def test_native_local_function_captures_member_access_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: list[int32] = [42]
    fn first() -> int32:
        return values.get(0)
    return first()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_local_function_recurses(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    fn sum_to(n: int32) -> int32:
        if n == 0:
            return 0
        return n + sum_to(n - 1)
    return sum_to(5)
""",
    )

    assert result.returncode == 15, result.stderr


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


def test_native_local_function_calls_enclosing_local_function(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    fn helper(value: int32) -> int32:
        return value + 1
    fn outer(value: int32) -> int32:
        fn inner() -> int32:
            return helper(value)
        return inner()
    return outer(41)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_generic_local_function_can_be_a_callable_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let base: int32 = 40
    fn add[T](value: T) -> int32:
        return base + 2
    let operation: Callable[int32, int32] = add[int32]
    return operation(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_local_function_scope_does_not_leak_after_branch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let value: int32 = 7
    if true:
        fn value() -> int32:
            return 1
    return value
""",
    )

    assert result.returncode == 7, result.stderr


def test_native_nested_local_function_retains_inherited_capture(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make_adder(base: int32) -> Callable[int32, int32]:
    fn outer(value: int32) -> Callable[int32, int32]:
        fn inner(delta: int32) -> int32:
            return base + value + delta
        return inner
    return outer(1)

fn main() -> int32:
    let add = make_adder(40)
    return add(1)
""",
    )

    assert result.returncode == 42, result.stderr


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


def test_native_local_function_narrows_captured_option_and_union(tmp_path: Path) -> None:
    # Coverage program: docs/examples/03-advanced/15f-union-patterns.sl.
    run_with_asan(
        tmp_path,
        """
        fn main() -> None:
            let label: Option[string] = `first-{1}`
            let missing: Option[string] = None
            let mixed: Union[int32, string] = `m{2}`
            let number: Union[int32, string] = 5
            fn lens() -> int64:
                if label is string:
                    return len(label)
                return -1
            fn absent() -> int64:
                if missing is string:
                    return len(missing)
                return -2
            fn which() -> string:
                if mixed is string:
                    return mixed
                return 'int'
            fn other() -> string:
                if number is string:
                    return number
                return 'int'
            print(lens())
            print(absent())
            print(which())
            print(other())
        """,
        "7\n-2\nm2\nint\n",
    )


def test_native_none_lambda_releases_the_value_it_drops(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn label(n: int32) -> string:
    return `n{n}`

fn main() -> None:
    let s = label(7)
    let items = [1, 2]
    let f = lambda -> None => label(1)
    let g = lambda -> None => s
    let k = lambda x: list[int32] -> None => x
    f()
    g()
    k(items)
    print(s)
    print(items)
""",
        "n7\n[1, 2]\n",
    )
