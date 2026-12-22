from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_coerces_scalar_class_in_distributed_free_call(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn accepts(value: Base, amount: int32) -> bool:
    return value.current() == amount + 1

fn main() -> None:
    let value: Derived = Derived()
    let amounts: any[int32] = any(1, 2)
    print(accepts(value, amounts))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false)\n"


@E2E_SKIP
def test_native_compiler_distributes_values_to_option_parameters(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Checker:
    pub fn valid(self, value: Option[int32]) -> bool:
        let expected: Option[int32] = 2
        return value == expected

fn valid(value: Option[int32]) -> bool:
    let expected: Option[int32] = 1
    return value == expected

fn main() -> None:
    let values: any[int32] = any(1, 2)
    let checks: any[bool] = valid(values)
    let checkers: any[Checker] = any(Checker())
    let method_checks: any[bool] = checkers.valid(values)
    print(checks)
    print(method_checks)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false)\nany(false, true)\n"


@E2E_SKIP
def test_native_compiler_rejects_parameter_dependent_default_in_distributed_function(
    tmp_path: Path,
) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32 = left + 1) -> int32:
    return left + right

fn main() -> None:
    let values: any[int32] = add(any(1, 2))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Distributed calls cannot use parameter-dependent defaults" in result.stderr


@E2E_SKIP
def test_native_compiler_preserves_earlier_junction_argument_when_later_argument_reassigns_it(
    tmp_path: Path,
) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32) -> int32:
    return left + right

fn main() -> None:
    let values: any[int32] = any(1, 2)
    let results: any[int32] = add(values, (values := any(3))[0])
    print(results)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(4, 5)\n"


@E2E_SKIP
def test_native_compiler_distributes_free_call_over_nested_tuple_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn is_first(pair: tuple[int64, int32]) -> bool:
    return match pair:
        (number, other) if number == int64(2) => other == int32(5)
        _ => false

fn main() -> None:
    let nested: any[all[tuple[int64, int32]]] = any(all((int64(2), int32(5)), (int64(3), int32(6))))
    print(is_first(nested))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false))\n"


@E2E_SKIP
def test_native_compiler_distributes_two_free_call_arguments_with_nested_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn combine(left: int32, right: int32) -> int32:
    return left * 10 + right

fn main() -> None:
    let left: any[all[int32], int32] = any(all(1, 2), 3)
    let right: all[int32] = all(4, 5)
    print(combine(left, right))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(14, 24), all(15, 25), 34, 35)\n"


@E2E_SKIP
def test_native_compiler_distributes_nested_second_free_call_argument(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn combine(left: int32, right: int32) -> int32:
    return left * 10 + right

fn main() -> None:
    let left: any[int32] = any(1, 2)
    let right: all[any[int32], int32] = all(any(4, 5), 6)
    print(combine(left, right))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(any(14, 15), 16, any(24, 25), 26)\n"


@E2E_SKIP
def test_native_compiler_releases_nested_tuple_call_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn mark(pair: tuple[int64, string]) -> bool:
    return true

fn main() -> None:
    let first: tuple[int64, string] = (int64(2), 'one')
    let second: tuple[int64, string] = (int64(3), 'two')
    let nested: any[all[tuple[int64, string]]] = any(all(first, second))
    print(mark(nested))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, true))\n"


@E2E_SKIP
def test_native_compiler_distributes_function_returning_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn wrap(value: int32) -> all[int32]:
    return all(value)

fn main() -> None:
    let values: any[int32] = any(1, 2)
    print(wrap(values))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(1), all(2))\n"


@E2E_SKIP
def test_native_compiler_distributes_constructor_calls(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

fn main() -> None:
    let counters: any[Counter] = Counter(any(1, 2))
    print(counters.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_distributes_constructor_over_nested_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

fn main() -> None:
    let values: any[all[int32], int32] = any(all(1, 2), 3)
    let counters: any[all[Counter], Counter] = Counter(values)
    print(counters.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(1, 2), 3)\n"


@E2E_SKIP
def test_native_compiler_preserves_nested_shape_with_two_distributed_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32) -> int32:
    return left + right

fn main() -> None:
    let left: any[all[int32]] = any(all(1, 2), all(3, 4))
    let right: any[int32] = any(10, 20)
    print(add(left, right))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(11, 12), all(21, 22), all(13, 14), all(23, 24))\n"


@E2E_SKIP
def test_native_compiler_preserves_modes_from_both_nested_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32) -> int32:
    return left + right

fn main() -> None:
    let left: any[all[int32]] = any(all(1, 2))
    let right: all[any[int32]] = all(any(10, 20))
    print(add(left, right))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(11, 21, 12, 22))\n"


@E2E_SKIP
def test_native_compiler_distributes_calls_over_junction_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let values: any[int32] = any(1, 2)
    let incremented: any[int32] = increment(values)
    print(incremented)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2, 3)\n"


@E2E_SKIP
def test_native_compiler_coerces_junction_members_to_function_parameters(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let values: any[int32] = increment(any(byte(1), 2))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2, 3)\n"


@E2E_SKIP
def test_native_compiler_uses_cartesian_product_for_multiple_call_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32) -> int32:
    return left + right

fn main() -> None:
    let values: any[int32] = add(any(1, 2), any(10, 20))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 21, 12, 22)\n"


@E2E_SKIP
def test_native_compiler_releases_managed_scalar_call_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn suffix(value: int32) -> string:
    return `v={value}`

fn measure(value: int32, suffix: string) -> int32:
    return value + int32(len(suffix))

fn main() -> None:
    let values: any[int32] = measure(any(1, 2), suffix(5))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(4, 5)\n"


@E2E_SKIP
def test_native_compiler_distributes_calls_with_void_returns(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn show(value: int32) -> None:
    print(value)
    return None

fn main() -> None:
    show(any(1, 2))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n"


@E2E_SKIP
def test_native_compiler_preserves_named_argument_evaluation_order(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn mark(value: int32) -> int32:
    print(value)
    return value

fn combine(left: int32, right: int32) -> int32:
    return left + right

fn main() -> None:
    let values: any[int32] = combine(right=any(mark(10), mark(20)), left=mark(1))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "10\n20\n1\nany(11, 21)\n"


@E2E_SKIP
def test_native_compiler_orders_call_products_by_source_argument_order(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn combine(left: int32, right: int32) -> int32:
    return left + right

fn main() -> None:
    let values: any[int32] = combine(right=any(10, 20), left=any(1, 2))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 12, 21, 22)\n"
