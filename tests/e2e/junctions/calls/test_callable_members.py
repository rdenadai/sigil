from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_stores_callable_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let operation: Callable[int32, int32] = increment
    let actions: any[Callable[int32, int32]] = any(operation)
    print(true)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_invokes_callable_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let operation: Callable[int32, int32] = increment
    let actions: any[Callable[int32, int32]] = any(operation, operation)
    print(actions(5))
    print(actions(any(1, 2)))
    let nested: any[all[int32]] = any(all(1, 2))
    print(actions(nested))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6, 6)\nany(2, 3, 2, 3)\nany(all(2, 3), all(2, 3))\n"


@E2E_SKIP
def test_native_compiler_invokes_distinct_callable_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn double(value: int32) -> int32:
    return value * 2

fn main() -> None:
    let actions: any[Callable[int32, int32]] = any(increment, double)
    print(actions(5))
    print(actions == actions)
    let inferred = any(increment, double)
    print(inferred(5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6, 10)\nany(true, false, false, true)\nany(6, 10)\n"


@E2E_SKIP
def test_native_compiler_evaluates_named_callable_junction_arguments_in_source_order(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let evaluations: int32 = 0

fn mark(value: int32) -> int32:
    evaluations := evaluations * 10 + value
    return value

fn combine(left: int32, right: int32) -> int32:
    return left * 10 + right

fn main() -> None:
    let actions = any(combine)
    print(actions(right=mark(2), left=mark(1)))
    print(evaluations)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(12)\n21\n"


@E2E_SKIP
def test_native_compiler_binds_named_arguments_in_nested_callable_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn combine(left: int32, right: int32) -> int32:
    return left * 10 + right

fn main() -> None:
    let actions = any(all(combine))
    print(actions(right=2, left=1))
    print(actions(right=any(3, 4), left=any(1, 2)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(12))\nany(all(13), all(23), all(14), all(24))\n"


@E2E_SKIP
def test_native_compiler_rejects_callable_junction_parameter_dependent_default(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32 = left + 1) -> int32:
    return left + right

fn main() -> None:
    let actions = any(add)
    print(actions(1))
""",
    )

    assert result.returncode != 0
    assert "Callable junctions cannot use parameter-dependent defaults" in result.stderr


@E2E_SKIP
def test_native_compiler_uses_independent_callable_junction_default(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32 = 2) -> int32:
    return left + right

fn main() -> None:
    let actions = any(all(add))
    print(actions(1))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(3))\n"


@E2E_SKIP
def test_native_compiler_uses_matching_callable_junction_defaults(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn first(value: int32 = 1) -> int32:
    return value

fn second(value: int32 = 1) -> int32:
    return value + 1

fn main() -> None:
    let actions = any(first, second)
    print(actions())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_invokes_nested_callable_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn double(value: int32) -> int32:
    return value * 2

fn main() -> None:
    let one: Callable[int32, int32] = increment
    let two: Callable[int32, int32] = double
    let actions: any[all[Callable[int32, int32]], Callable[int32, int32]] = any(all(one, two), two)
    print(actions(5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(6, 10), 10)\n"


@E2E_SKIP
def test_native_compiler_distributes_callable_junction_arguments_cartesian(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn combine(left: int32, right: int32) -> int32:
    return left * 10 + right

fn main() -> None:
    let operation: Callable[int32, int32, int32] = combine
    let actions: all[Callable[int32, int32, int32]] = all(operation, operation)
    let left: any[int32] = any(1, 2)
    let right: all[int32] = all(3, 4)
    print(actions(left, right))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "all(13, 14, 23, 24, 13, 14, 23, 24)\n"


@E2E_SKIP
def test_native_compiler_invokes_distinct_callable_signatures(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn echo(value: string) -> string:
    return value

fn main() -> None:
    let numeric: Callable[int32, int32] = increment
    let textual: Callable[string, string] = echo
    let numbers: any[Callable[int32, int32]] = any(numeric)
    let strings: any[Callable[string, string]] = any(textual)
    print(numbers(1))
    print(strings('x'))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2)\nany('x')\n"


@E2E_SKIP
def test_native_compiler_rejects_incompatible_callable_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn echo(value: string) -> string:
    return value

fn main() -> None:
    let actions: any[Callable[int32, int32], Callable[string, string]] = any(increment, echo)
    print(actions(5))
""",
    )

    assert result.returncode != 0
    assert "Callable junction members require compatible signatures" in result.stderr


@E2E_SKIP
def test_native_compiler_orders_named_callable_junction_products_by_source(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn combine(left: int32, right: int32) -> int32:
    return left * 10 + right

fn main() -> None:
    let actions = any(combine)
    print(actions(right=any(3, 4), left=any(1, 2)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(13, 23, 14, 24)\n"


@E2E_SKIP
def test_native_compiler_binds_heterogeneous_named_callable_junction_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn pick(left: int32, right: string) -> string:
    return right

fn main() -> None:
    let actions = any(pick)
    print(actions(right=any('a', 'b'), left=any(1, 2)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any('a', 'a', 'b', 'b')\n"


@E2E_SKIP
def test_native_compiler_calls_callable_junction_returning_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn wrap(value: int32) -> all[int32]:
    return all(value)

fn main() -> None:
    let operation: Callable[int32, all[int32]] = wrap
    let actions: any[Callable[int32, all[int32]]] = any(operation)
    print(actions(1))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(1))\n"
