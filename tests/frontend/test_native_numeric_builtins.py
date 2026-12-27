"""Test native scalar extrema, argument ownership and checked absolute values."""

from pathlib import Path
import signal

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_evaluates_numeric_builtins(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn item(number: int32) -> string:
    return `item-{number}`
fn main():
    let wide: int64 = 9000000000
    print(max(wide, 3))
    print(min(...(5, 2)))
    print(min(float64('nan'), 2.5) == 2.5)
    print(max(-1.5, 3.5) == 3.5)
    print(abs(-2.5) == 2.5)
    print(abs(-4))
    print(min(item(3), item(2)))
    print(max(item(3), item(2)))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "9000000000\n2\ntrue\ntrue\ntrue\n4\nitem-2\nitem-3\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_traps_on_absolute_value_of_the_integer_minimum(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn smallest() -> int32:
    return -2147483648
fn main():
    print(abs(smallest()))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert result.returncode == -signal.SIGILL
    assert result.stdout == ""
    assert "abs: integer overflow" in result.stderr


@pytest.mark.e2e
def test_native_codegen_keeps_float64_precision_in_generic_inference(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn both[T](first: T, second: T) -> list[T]:
    return [first, second]
fn main():
    let rate: float64 = 0.25
    print(both(0.1, rate))
    print(both(rate, -(0.1)))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "[0.1, 0.25]\n[0.25, -0.1]\n", "")


@pytest.mark.e2e
def test_native_codegen_rounds_literals_like_python(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    let tiny_single: float32 = 1e-50
    let tiny_double: float64 = 1e-500
    let subnormal_single: float32 = 1e-45
    let subnormal_double: float64 = 5e-324
    let midpoint: float32 = 1.000000059604644775390625000000001
    let exponent: float64 = 1_2E-1
    let expected: float64 = 1.2
    print(tiny_single == 0.0)
    print(tiny_double == 0.0)
    print(subnormal_single > 0.0)
    print(subnormal_double > 0.0)
    print(midpoint == 1.0)
    print(exponent == expected)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\n" * 6, "")


@pytest.mark.e2e
def test_native_codegen_accepts_int64_minimum_literals(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    let decimal = -9_223_372_036_854_775_808
    let hex = -0x8000_0000_0000_0000
    let octal = -0o1000000000000000000000
    let binary = -0b1_0000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000
    let constant = comptime -9223372036854775808
    print(decimal)
    print(hex == decimal and octal == decimal and binary == decimal)
    print(constant == decimal)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "-9223372036854775808\ntrue\ntrue\n", "")
