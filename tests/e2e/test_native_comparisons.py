from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


# Coverage: docs/examples/01-basics/09-chained-comparisons.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_chained_comparison_evaluates_operands_once_in_order(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn left() -> int32:
    print('left')
    return 0

fn middle() -> int32:
    let values: list[int32] = [1]
    print('middle')
    return values.get(0)

fn right() -> int32:
    print('right')
    return 2

fn main() -> None:
    print(left() < middle() <= right())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "left\nmiddle\nright\ntrue\n"


def test_native_chained_comparison_short_circuits_later_operands(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn later() -> int32:
    let values: list[int32] = [4]
    print('later')
    return values.get(0)

fn main() -> None:
    print(1 < 0 < later())
    print(0 < 1 < 0 < later())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "false\nfalse\n"


def test_native_chained_comparison_supports_mixed_directions_and_numeric_types(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let integers = int64(0) < int64(1) <= int64(2) > int64(0)
    let single = float32(0.0) < float32(1.0) <= float32(2.0)
    let double = float64(0.0) < float64(1.0) < float64(2.0)
    let bytes = b'A' < b'B' <= b'C'
    print(integers)
    print(single)
    print(double)
    print(bytes)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\ntrue\ntrue\ntrue\n"


def test_native_chained_comparison_in_return_pipe(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn is_between(value: int32) -> bool:
    return value |> _ > 0 < 10

fn main() -> None:
    print(is_between(5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_chained_comparison_as_call_argument_pipe(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn report(value: bool) -> None:
    print(value)
    return None

fn main() -> None:
    report(5 |> _ > 0 < 10)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_chained_pipe_can_compare_len_of_temporary_collection(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make_value() -> int32:
    print('element')
    return 1

fn in_range(value: int32) -> bool:
    return value |> _ < int32(len([make_value()])) < 10

fn main() -> None:
    print(in_range(0))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "element\ntrue\n"


@pytest.mark.parametrize("kind", ["float32", "float64"])
def test_nan_differs_from_every_number(tmp_path: Path, kind: str) -> None:
    """Covers docs/examples/01-basics/04-operators.sl."""
    result = run_program(
        tmp_path,
        f"""fn differs(left: {kind}, right: {kind}) -> bool:
    if left != right:
        return true
    return false

fn main() -> None:
    let zero: {kind} = 0.0
    let one: {kind} = 1.0
    let nan: {kind} = zero / zero
    let both: any[{kind}] = any(nan, one)
    print(nan == nan)
    print(nan != nan)
    print(nan != one)
    print(one != nan)
    print(one != one)
    print(one != zero)
    print(differs(nan, nan))
    print(differs(one, one))
    print(nan < one)
    print(nan >= one)
    print(bool(nan))
    print(bool(zero))
    if both != one:
        print('junction')
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "false", "true", "true", "true", "false", "true", "true", "false", "false", "false", "false", "false", "junction",
    ]  # fmt: skip


def test_unions_compare_by_member_and_release_temporaries(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn pick(n: int32) -> (Union[int32, string]):
    if n > 0:
        return `s{n}`
    return n

fn main() -> None:
    let text = pick(2)
    let number = pick(-2)
    print(text == pick(2))
    print(pick(2) == pick(3))
    print(text != number)
    print(number == pick(-2))
    let left: Union[int32, float64] = 1
    let right: Union[int32, float64] = 1.0
    print(left == right)
""",
        "true\nfalse\ntrue\ntrue\nfalse\n",
    )
