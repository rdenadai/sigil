"""Result propagation is local to a lambda, even in a function with a different Result."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_try_in_lambda_does_not_borrow_the_enclosing_success_type(tmp_path: Path) -> None:
    source = """fn parse() -> Result[int32, string]:
    return Ok(3)
fn outer() -> Result[int32, string]:
    let compute = lambda v: int32 -> int32 => try parse()
    return Ok(compute(1))
fn main() -> None:
    print(outer())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0300" in result.stderr
    assert "try expression requires enclosing function to return Result" in result.stderr


def test_try_in_lambda_wraps_managed_success_and_restores_the_outer_result(tmp_path: Path) -> None:
    source = """fn read() -> Result[list[int32], string]:
    return Ok([7])
fn next() -> Result[int32, int32]:
    return Ok(2)
fn outer() -> Result[int32, int32]:
    let compute = lambda v: int32 -> Result[list[int32], string] => try read()
    let expected: Result[list[int32], string] = Ok([7])
    print(compute(1) == expected)
    let value = try next()
    return Ok(value + 1)
fn main() -> None:
    let expected: Result[int32, int32] = Ok(3)
    print(outer() == expected)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\ntrue\n"
