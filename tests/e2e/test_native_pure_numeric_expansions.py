"""A literal expansion participates in the same alias proof as its enclosing expression."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("noisy", [False, True])
def test_expanded_literal_in_a_module_read_proof(tmp_path: Path, noisy: bool) -> None:
    expansion = "echo($value)" if noisy else "$value * 2"
    source = f"""record Number:
    n: int32
let offset = 1
fn echo(value: int32) -> int32:
    print(value)
    return value
literal twice: int32 = {expansion}
pure fn read(number: Number) -> int32:
    assert number.n == 1
    return offset + 3twice
fn main() -> None:
    print(read(Number {{ n: 1 }}))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if noisy:
        assert result.returncode != 0
        assert "E0390" in result.stderr
        assert "calls 'echo'" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "7\n"
