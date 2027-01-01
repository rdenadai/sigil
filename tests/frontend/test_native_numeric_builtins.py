"""Test native scalar extrema, argument ownership and checked absolute values."""

from pathlib import Path
import signal

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_compiler_keeps_the_numeric_arithmetic_method_type(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    let total: int64 = 10
    print(total.add(other=3))
    print(byte(51).multiply(byte(5)))
    let ratio: float64 = 3.0
    print(ratio.divide(2) == 1.5)
    let value = complex(2.0, 3.0)
    print(value.negate() == complex(-2.0, -3.0))
    print(value.multiply(complex(2.0, 0.0)) == complex(4.0, 6.0))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "13\n255\ntrue\ntrue\ntrue\n", "")


@pytest.mark.e2e
def test_native_byte_arithmetic_method_traps_on_overflow(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    let value: byte = byte(200)
    print(value.add(byte(56)))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert result.returncode == -signal.SIGILL
    assert result.stdout == ""
    assert "integer overflow" in result.stderr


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


@pytest.mark.e2e
def test_extrema_place_arithmetic_literals_in_either_position(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    let narrow: int8 = 4
    let wide: int64 = 8
    let real: float64 = 5.0
    print(max(narrow, 130 - 3))
    print(min(1 + 2, wide))
    print(min(real, 1 + 2) == 3.0)
    print(max(1.0 + 2.0, real) == 5.0)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "127\n3\ntrue\ntrue\n", "")


def test_extrema_reject_out_of_range_expression(native_check_binary: Path, tmp_path: Path) -> None:
    from tests.frontend.native_check import run_check

    (tmp_path / "main.sl").write_text("fn small(n: int8) -> int8:\n    return min(n, 127 + 1)\n")
    result = run_check(native_check_binary, tmp_path, "main.sl")
    assert result.returncode == 1
    assert "E0380" in result.stderr and "Value 128 out of range for int8" in result.stderr


@pytest.mark.e2e
def test_integer_match_and_sibling_arguments_share_the_wider_type(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn first[T](a: T, b: T) -> T:
    return a
fn main():
    let n: int64 = 2
    let small = [first(match n:
        1 => 3
        _ => 4
    , n)]
    let wide = [first(match n:
        1 => 3
        _ => 5000000000
    , 4)]
    let a: list[int64] = small
    let b: list[int64] = wide
    print(a)
    print(b)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "[4]\n[5000000000]\n", "")


@pytest.mark.e2e
def test_native_list_of_optional_int8_literals(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main() -> None:
    let xs: list[Option[int8]] = [1, None, -128, 127]
    print(xs)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "[1, None, -128, 127]\n", "")


@pytest.mark.e2e
def test_math_callbacks_take_two_arguments_and_keep_nonfinite_constants(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.numbers.math as math

const MISSING: float64 = comptime math.NAN
const LIMIT: float64 = comptime -math.INFINITY

fn main() -> None:
    let distance = math.hypot
    let power = math.pow
    print(distance(3.0, 4.0))
    print(power(2.0, 3.0))
    print(math.is_nan(MISSING))
    print(LIMIT)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "5\n8\ntrue\n-inf\n", "")
