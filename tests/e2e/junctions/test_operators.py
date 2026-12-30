from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_postfix_updates_only_junction_binding(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2)
    let alias: any[int32] = values
    let before: any[int32] = values++
    print(before)
    print(values)
    print(alias)
    values--
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany(2, 3)\nany(1, 2)\nany(1, 2)\n"


@E2E_SKIP
def test_native_compiler_postfix_preserves_nested_junction_modes(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[all[int32]] = any(all(1, 2))
    let before: any[all[int32]] = values++
    print(before)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(1, 2))\nany(all(2, 3))\n"


@E2E_SKIP
def test_native_compiler_postfix_handles_float_and_complex_junction_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let decimals: all[float64] = all(float64(1.5))
    print(decimals--)
    print(decimals)
    let values: any[complex] = any(complex(real=1.0, imag=2.0))
    let alias: any[complex] = values
    print(values++)
    print(values)
    print(alias)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "all(1.5)\nall(0.5)\nany(1+2i)\nany(2+2i)\nany(1+2i)\n"


@E2E_SKIP
def test_native_compiler_rejects_postfix_overflow_on_junction_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int8] = any(int8(127))
    values++
""",
        capture_native_output=True,
    )

    assert result.returncode != 0


@E2E_SKIP
def test_native_compiler_postfix_updates_global_and_local_junction_bindings(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let values: any[int32] = any(1)

fn main() -> None:
    print(values++)
    print(values)
    let current: any[int32] = any(2)
    fn advance() -> any[int32]:
        let snapshot = current
        return snapshot++
    print(advance())
    print(advance())
    print(current)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\nany(2)\nany(2)\nany(2)\nany(2)\n"


@E2E_SKIP
@pytest.mark.parametrize("operator", ["++", "--"])
@pytest.mark.parametrize("mode", ["any", "all"])
def test_postfix_rejects_captured_junction(tmp_path: Path, operator: str, mode: str) -> None:
    result = run_program(
        tmp_path,
        f"""fn main() -> None:
    let current: {mode}[int32] = {mode}(2)
    fn advance() -> {mode}[int32]:
        return current{operator}
    print(advance())
""",
        capture_native_output=True,
    )
    assert result.returncode != 0
    assert "E0366" in result.stderr
    assert "Cannot assign to captured variable 'current'" in result.stderr


@E2E_SKIP
def test_native_compiler_postfix_updates_qualified_module_junction_binding(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        "export let values: any[int32] = any(1, 2)\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """import state

fn main() -> None:
    let snapshot: any[int32] = state.values
    print(state.values++)
    print(state.values)
    print(snapshot)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany(2, 3)\nany(1, 2)\n"


@E2E_SKIP
def test_native_compiler_rejects_postfix_on_constant_module_junction(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        "export const values: any[int32] = any(1)\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """import state

fn main() -> None:
    state.values++
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Postfix increment requires mutable module junction" in result.stderr


@E2E_SKIP
def test_native_compiler_postfix_updates_junction_class_field_binding(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Holder:
    pub values: any[int32] = any(1, 2)

fn main() -> None:
    let holder: Holder = Holder()
    let alias: any[int32] = holder.values
    print(holder.values++)
    print(holder.values)
    print(alias)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany(2, 3)\nany(1, 2)\n"


@E2E_SKIP
def test_native_compiler_uses_leftmost_mode_for_mixed_junction_operands(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    print(any(1, 2) + all(10, 20))
    print(all(1, 2) + any(10, 20))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 21, 12, 22)\nall(11, 21, 12, 22)\n"


@E2E_SKIP
def test_native_compiler_dispatches_many_binary_junction_cases(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let left: any[int32, int32, int32] = any(1, 2, 3)
    let right: any[int32, int32, int32] = any(10, 20, 30)
    print(left + right)
    let flags: any[bool, bool, bool, bool, bool, bool, bool, bool] = any(true, false, true, false, true, false, true, false)
    print(not flags)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert (
        result.stdout
        == "any(11, 21, 31, 12, 22, 32, 13, 23, 33)\nany(false, true, false, true, false, true, false, true)\n"
    )


@E2E_SKIP
def test_native_compiler_snapshots_binary_left_operand_before_right_operand(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2)
    let sums: any[int32] = values + (values := any(10))
    print(sums)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 12)\n"


@E2E_SKIP
def test_native_compiler_distributes_unary_over_temporary_junction_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    enabled: bool = true

fn main() -> None:
    print(not any(Box()).enabled)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(false)\n"


@E2E_SKIP
def test_native_compiler_distributes_complex_junction_comparisons(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[complex] = any(complex(1.0, 0.0), complex(2.0, 0.0))
    let matches: any[bool] = values == complex(1.0, 0.0)
    print(matches)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false)\n"


@E2E_SKIP
def test_native_compiler_distributes_option_complex_junction_comparisons(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let first: Option[complex] = complex(1.0, 0.0)
    let second: Option[complex] = complex(2.0, 0.0)
    let values: any[Option[complex]] = any(first, second)
    let matches: any[bool] = values == first
    print(matches)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false)\n"


@E2E_SKIP
def test_native_compiler_distributes_operators_and_collapses_boolean_results(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2)
    let sums: any[int32] = values + 10
    let pairs: any[int32] = any(1, 2) + any(10, 20)
    let found: bool = values > 1
    let all_positive: bool = all(1, 2) > 0
    let every: all[bool] = all(true, true)
    let empty_any: any[bool] = any()
    let empty_all: all[bool] = all()
    let any_empty: bool = empty_any
    let all_empty: bool = empty_all
    print(sums)
    print(pairs)
    print(found)
    print(all_positive)
    print(every)
    print(any_empty)
    print(all_empty)
    if any(true, false):
        print('any condition')
    if all(true, true):
        print('all condition')
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "any(11, 12)\nany(11, 21, 12, 22)\ntrue\ntrue\nall(true, true)\nfalse\ntrue\nany condition\nall condition\n"
    )


@E2E_SKIP
def test_native_compiler_collapses_boolean_junctions_in_variables_and_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn accept(flag: bool) -> bool:
    return flag

fn main() -> None:
    let selected: bool = any(false, true)
    print(selected)
    print(accept(all(true, false)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\nfalse\n"


@E2E_SKIP
def test_native_compiler_collapses_nested_boolean_junctions_per_mode(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let outer_any: any[all[bool]] = any(all(true, false), all(true, true))
    let outer_all: all[any[bool]] = all(any(false, false), any(false, true))
    let first: bool = outer_any
    let second: bool = outer_all
    print(first)
    print(second)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\nfalse\n"


@E2E_SKIP
def test_native_compiler_collapses_boolean_junctions_in_function_returns(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn positive(values: any[int32]) -> bool:
    return values > 0

fn main() -> None:
    print(positive(any(1, -2)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_collapses_boolean_junctions_in_assertions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    assert any(false, true)
    assert all(true, true)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr


@E2E_SKIP
def test_native_compiler_distributes_unary_operators(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2)
    let negative: any[int32] = -values
    let complemented: any[int32] = ~values
    let flags: all[bool] = all(true, false)
    let inverted: all[bool] = not flags
    print(negative)
    print(complemented)
    print(inverted)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(-1, -2)\nany(-2, -3)\nall(false, true)\n"


@E2E_SKIP
def test_native_compiler_distributes_logical_operators(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let left: any[bool] = any(true, false)
    let right: any[bool] = any(false, true)
    let conjunction: any[bool] = left and right
    let disjunction: all[bool] = all(false, true) or all(true, false)
    print(conjunction)
    print(disjunction)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(false, true, false, false)\nall(true, false, true, true)\n"


@E2E_SKIP
def test_native_compiler_evaluates_junction_logical_operands_once_without_short_circuit(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let evaluations: int32 = 0

fn flags() -> any[bool]:
    evaluations := evaluations + 1
    return any(true, false)

fn main() -> None:
    let falses: any[bool] = any(false)
    print(falses and flags())
    let trues: all[bool] = all(true)
    print(trues or flags())
    print(evaluations)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(false, false)\nall(true, true)\n2\n"


def test_none_members_are_compared(tmp_path: Path) -> None:
    source = "fn main() -> None:\n    print(None == any(None, None))\n    print(all(None, None) != None)\n"
    result = run_program(tmp_path, source)
    assert (result.returncode, result.stdout) == (0, "any(true, true)\nall(false, false)\n")
