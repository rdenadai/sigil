"""A bound can hold for an unboxed type without permitting protocol storage."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_comparable_is_a_bound_for_scalars(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: Comparable = 1
    print(value)
""",
        capture_native_output=True,
    )
    assert result.returncode != 0
    assert "E0305" in result.stderr
    assert "A value of type int32 cannot become a value of protocol 'Comparable'" in result.stderr
    assert "[T: Comparable]" in result.stderr


def test_comparable_accepts_string_refinements(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """type Name = string where value != ''
fn top[T: Comparable](value: T) -> T:
    return max(value, value)
fn main() -> None:
    let name: Name = 'Ada'
    print(top(name))
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "Ada\n"


def test_empty_literal_in_comparison_uses_only_matching_union_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let empty: list[string] = []
    let values: list[Union[int64, list[string]]] = [empty, 1]
    for value in values:
        print(value == [])
        print([] != value)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\nfalse\nfalse\ntrue\n"
