"""Mutations and sort callbacks in pure functions."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("member", ["reverse()", "pop_first()"])
def test_reordering_a_parameter_is_a_write(tmp_path: Path, member: str) -> None:
    source = f"""pure fn change(values: list[int32]) -> int64:
    values.{member}
    return values.len()
fn main() -> None:
    print(1)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0391" in result.stderr


@pytest.mark.parametrize("callback", ["noisy", "lambda n => n"])
def test_sort_calls_its_key_even_for_a_fresh_list(tmp_path: Path, callback: str) -> None:
    source = f"""let seen: list[int32] = []
fn noisy(n: int32) -> int32:
    seen.append(n)
    return n
pure fn change() -> int32:
    let values: list[int32] = [2, 1]
    values.sort(descending=true, by={callback})
    values.reverse()
    return values.pop_first() ?? 0
fn main() -> None:
    print(change())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if callback == "noisy":
        assert result.returncode != 0
        assert "E0390" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "1\n"
