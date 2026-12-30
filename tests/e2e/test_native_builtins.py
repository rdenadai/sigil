"""End-to-end native tests for the built-in functions.

Each test compiles a small Sigil program through the full pipeline
(lex -> parse -> analyze -> codegen -> llc -> cc) and executes the
resulting binary, checking its stdout against the expected output.

Skipped when the native toolchain (llc, cc) is unavailable.
"""

from __future__ import annotations

import re
import shutil
import signal
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compiler_command, run_program


pytestmark = [pytest.mark.e2e, E2E_SKIP]


ROOT = Path(__file__).parents[2]


def _run_and_capture(tmp_path: Path, source: str) -> subprocess.CompletedProcess[str]:
    return run_program(tmp_path, source, capture_native_output=True)


def test_print_i32(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(42)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_print_string(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print('hello')
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "hello\n"


def test_print_bool_true_and_false(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(true)
    print(false)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\nfalse\n"


def test_print_float64(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(3.14)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "3.14"


def test_complex_constructor_forms(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(complex(3))
    print(complex(real=3))
    print(complex(imag=4))
    print(complex(imag=4, real=3))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3+0i\n3+0i\n0+4i\n3+4i\n"


def test_complex_literal_codegen(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(3i)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0+3i\n"


def test_byte_literal_promotes_to_int32(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let value: int32 = b'A' + 1
    print(value)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "66\n"


def test_byte_operations_use_unsigned_int32_values(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(int32(b'\\xff'))
    print(b'\\xff' + b'\\x01')
    print(b'\\xff' // b'\\x02')
    print(b'\\xff' % b'\\x02')
    print(b'\\xff' > b'\\x01')
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "255\n256\n127\n1\ntrue\n"


def test_byte_bitwise_shift_and_power_operations(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(b'\\xff' & b'\\x0f')
    print(b'\\xf0' | b'\\x0f')
    print(b'\\xff' ^ b'\\x0f')
    print(b'\\x01' << 7)
    print(b'\\xff' >> 4)
    print(b'\\x02' ** 8)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "15\n255\n240\n128\n15\n256\n"


def test_byte_division_promotes_to_float(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(b'\\xff' / 2)
    print(b'\\xff' / int64(2))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "127.5\n127.5\n"


def test_byte_escape_literals_preserve_values(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(b'\\x00')
    print(b'\\n')
    print(b'\\xff')
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n10\n255\n"


@pytest.mark.parametrize(
    "source",
    ["b'A' << (0 - 1)", "b'A' << 32", "b'A' << int64(32)", "b'A' >> 32", "2 ** (0 - 1)", "b'\\x02' ** 31"],
)
def test_integer_shift_and_power_invalid_values_trap(tmp_path: Path, source: str) -> None:
    result = _run_and_capture(
        tmp_path,
        f"""fn main() -> None:
    let value = {source}
""",
    )
    assert result.returncode != 0
    assert re.fullmatch(
        r"Runtime error: (the shift count is .*|integer power with a negative exponent|integer overflow)\n"
        r"  --> program\.sl:2:\d+\n",
        result.stderr,
    )


@pytest.mark.parametrize("operator", ["//", "%"])
def test_byte_division_by_zero_traps(tmp_path: Path, operator: str) -> None:
    result = _run_and_capture(
        tmp_path,
        f"""fn main() -> None:
    let value: int32 = b'A' {operator} b'\\x00'
""",
    )
    assert result.returncode != 0
    assert result.stderr == "Runtime error: division by zero\n  --> program.sl:2:29\n"


def test_complex_components_accept_float32_and_byte(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let fraction: float32 = 1.5
    print(complex(fraction, b'\\x02'))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1.5+2i\n"


def test_complex_components_accept_all_numeric_types(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let b: byte = b'\\x02'
    let i8: int8 = int8(3)
    let i32: int32 = 4
    let i64: int64 = int64(5)
    let f32: float32 = 6.5
    let f64: float64 = 7.5
    print(complex(b, i8))
    print(complex(i32, i64))
    print(complex(f32, f64))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2+3i\n4+5i\n6.5+7.5i\n"


def test_mixed_complex_arithmetic_promotes_real_operand(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(complex(1) + 2)
    print(2 + complex(1))
    print(complex(2) * 3)
    print(complex(3, 4) - 2)
    print(2 - complex(3, 4))
    print(complex(3, 4) / 2)
    print(2 / complex(3, 4))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3+0i\n3+0i\n6+0i\n1+4i\n-1-4i\n1.5+2i\n0.24-0.32i\n"


def test_mixed_complex_equality_promotes_real_operand(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(complex(1) == 1)
    print(complex(1) != 2)
    print(1 == complex(1))
    print(2 != complex(1))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\ntrue\ntrue\ntrue\n"


@pytest.mark.parametrize("source", ["byte(256)", "byte(0 - 1)", "byte(256.0)"])
def test_byte_conversion_traps_out_of_range(tmp_path: Path, source: str) -> None:
    result = _run_and_capture(
        tmp_path,
        f"""fn main() -> None:
    let value: byte = {source}
""",
    )
    assert result.returncode != 0
    assert re.fullmatch(
        r"Runtime error: the (float )?value does not fit (byte|the integer type)\n  --> program\.sl:2:23\n",
        result.stderr,
    )


def test_byte_conversion_accepts_range_boundaries(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(byte(0))
    print(byte(255))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n255\n"


def test_byte_conversion_traps_negative_int8(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let value: int8 = int8(0 - 1)
    let narrowed: byte = byte(value)
""",
    )
    assert result.returncode != 0
    assert result.stderr == "Runtime error: the value does not fit byte\n  --> program.sl:3:26\n"


def test_len_string(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(len('hello'))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "5\n"


def test_len_list_int32(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let xs: list[int32] = [1, 2, 3, 4, 5]
    print(len(xs))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "5\n"


def test_len_map_string_int32(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let m: map[string, int32] = {'a': 1, 'b': 2}
    print(len(m))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n"


def test_abs_int32(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let x: int32 = 0 - 7
    print(abs(x))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_abs_int32_zero(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(abs(0))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n"


def test_abs_int64_negative(tmp_path: Path) -> None:
    """abs of an int64 negative value exercises the wider intrinsic."""
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let z: int64 = 0
    let thousand: int64 = 1000
    let neg: int64 = z - thousand
    print(abs(neg))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1000\n"


def test_abs_float64_positive(tmp_path: Path) -> None:
    """Smoke for abs(f64); the intrinsic is asserted in the codegen test."""
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let f: float64 = 2.5
    print(abs(f))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "2.5"


def test_min_max_float32(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let a: float32 = 1.5
    let b: float32 = 0.5
    print(min(a, b))
    print(max(a, b))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0.5\n1.5"


def test_min_max_negative_int(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let a: int32 = 0 - 3
    let b: int32 = 0 - 7
    print(min(a, b))
    print(max(a, b))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "-7\n-3\n"


def test_min_max_equal_values(tmp_path: Path) -> None:
    """min(x, x) and max(x, x) must return x."""
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(min(5, 5))
    print(max(5, 5))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "5\n5\n"


def test_len_set_int32(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let s: set[int32] = {1, 2, 3}
    print(len(s))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n"


def test_len_empty_string(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(len(''))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n"


def test_len_single_element_list(tmp_path: Path) -> None:
    """Boundary: a list with one element has length 1."""
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let xs: list[int32] = [42]
    print(len(xs))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


def test_len_single_char_string(tmp_path: Path) -> None:
    """Boundary: a one-character string has length 1."""
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(len('x'))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


def test_multiple_builtins_in_one_program(tmp_path: Path) -> None:
    """A realistic program that exercises every builtin in a single main.

    Guards against regressions where one builtin silently breaks another
    at codegen or linking time.
    """
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let xs: list[int32] = [3, 1, 4, 1, 5]
    print(len(xs))
    print(abs(0 - 7))
    print(min(3, 7))
    print(max(3, 7))
    print(len('sig'))
    let greeting: string = 'hi'
    print(len(greeting))
""",
    )
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines == ["5", "7", "3", "7", "3", "2"]


def test_abs_float32(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let f: float32 = 2.5
    print(abs(f))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "2.5"


def test_min_max_int32(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    print(min(3, 7))
    print(max(3, 7))
    print(min(7, 3))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n7\n3\n"


def test_min_max_float64(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let a: float64 = 1.5
    let b: float64 = 0.5
    print(min(a, b))
    print(max(a, b))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0.5\n1.5"


def test_print_inside_main_with_function_call(tmp_path: Path) -> None:
    """The analyzer-registered 'print' works for plain expression statements
    in main. (Functions returning None that only call print are not yet
    supported by codegen; an explicit return is required.)"""
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let name: string = 'world'
    print(name)
    return
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "world\n"


def test_print_runtime_is_linked(tmp_path: Path) -> None:
    """Smoke: the compiled binary actually contains sigil_print_string.

    This guards against silent regressions where print is wired into the
    IR but the C helper is forgotten in runtime_sources.
    """
    program = tmp_path / "program.sl"
    build_dir = tmp_path / "build"
    program.write_text("fn main() -> None:\n    print('x')\n")
    subprocess.run(
        [*compiler_command(legacy=True), str(program), "--build-dir", str(build_dir)],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    binary = build_dir / "program"
    if shutil.which("nm") is None:
        pytest.skip("nm not available")
    symbols = subprocess.run(
        ["nm", str(binary)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "sigil_print_string" in symbols.stdout


@pytest.mark.parametrize("options", [[], ["--verbose"]], ids=["quiet", "verbose"])
def test_cli_runs_deep_coalesce(tmp_path: Path, options: list[str]) -> None:
    program = tmp_path / "program.sl"
    chain = "value ?? " * 1200 + "7"
    program.write_text(f"fn main() -> None:\n    let value: Option[int32] = None\n    print({chain})\n")

    result = subprocess.run(
        [*compiler_command(legacy=True, unbuffered=True), str(program), "--run", *options],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
    assert "7" in result.stdout.splitlines()
    assert "ASTNode(" in (tmp_path / "build/program_ast.txt").read_text()
    if options:
        assert "AST:" in result.stdout
        assert "Semantic Analysis:" in result.stdout


def _run_with_stdin(tmp_path: Path, source: str, stdin_input: str) -> subprocess.CompletedProcess[str]:
    """Compile, then execute with the given stdin payload."""
    return run_program(tmp_path, source, capture_native_output=True, input_data=stdin_input)


def test_input_reads_line_from_stdin(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let name: string = input()
    print(name)
""",
        "hello world\n",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "hello world\n"


def test_input_strips_trailing_newline(tmp_path: Path) -> None:
    """The trailing \\n is consumed by sigil_input_line."""
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let line: string = input()
    print(len(line))
""",
        "abc\n",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n"


def test_input_reads_long_line_as_one_value(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let first: string = input()
    let second: string = input()
    print(len(first))
    print(second)
""",
        "a" * 5000 + "\nsecond\n",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "5000\nsecond\n"


def test_for_binding_does_not_overwrite_outer_variable(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let value: int32 = 99
    for value in [1]:
        print(value)
    print(value)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n99\n"


def test_input_reads_eof_terminated_line(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let line: string = input()
    print(line)
""",
        "abc",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "abc\n"


def test_input_strips_carriage_return_before_newline(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let line: string = input()
    print(line)
""",
        "abc\r\n",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "abc\n"


def test_input_empty_on_eof(tmp_path: Path) -> None:
    """When stdin closes without data, input() returns an empty string."""
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let line: string = input()
    print(len(line))
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n"


def test_cast_string_to_int_via_input(tmp_path: Path) -> None:
    """The typical 'read a number from stdin' pattern works."""
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let line: string = input()
    let n: int32 = int32(line)
    print(n)
""",
        "42\n",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_cast_string_to_float_via_input(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let line: string = input()
    let f: float64 = float64(line)
    print(f)
""",
        "3.14\n",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "3.14"


def test_cast_string_to_bool_via_input(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let line: string = input()
    let b: bool = bool(line)
    print(b)
""",
        "true\n",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_cast_int_to_int_widening(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let small: int32 = 42
    let big: int64 = int64(small)
    print(big)
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_cast_int_to_string_then_print(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let s: string = string(42)
    print(s)
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_cast_bool_to_string(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    print(string(true))
    print(string(false))
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\nfalse\n"


def test_cast_invalid_string_aborts(tmp_path: Path) -> None:
    """input_int() on a non-numeric string aborts with a clear message."""
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let s: string = input()
    let n: int32 = int32(s)
    print(n)
""",
        "not_a_number\n",
    )
    assert result.returncode != 0
    assert "cannot parse" in result.stderr.lower() or "int32" in result.stderr.lower()


@pytest.mark.parametrize("target", ["int32", "int64", "float64"])
@pytest.mark.parametrize("suffix", ["\\n", "\\n\\n", "\\ntrailing"])
def test_numeric_string_cast_consumes_input(tmp_path: Path, target: str, suffix: str) -> None:
    result = _run_and_capture(
        tmp_path,
        f"""fn main() -> None:
    print({target}('12{suffix}'))
""",
    )
    if suffix == "\\n":
        assert result.returncode == 0, result.stderr
        assert result.stdout == "12\n"
    else:
        assert (tmp_path / "build/program").is_file(), result.stderr
        assert result.returncode == -signal.SIGABRT, result.stderr
        assert f"as {target}" in result.stderr


def test_cast_string_with_embedded_nul_aborts(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let s: string = '12\\u{0000}x'
    let n: int32 = int32(s)
    print(n)
""",
        "",
    )
    assert result.returncode != 0
    assert "NUL" in result.stderr


def test_byte_roundtrip(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let n: int32 = 65
    let b: byte = byte(n)
    print(int32(b))
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "65\n"


def test_complex_arithmetic(tmp_path: Path) -> None:
    """(2+3i) + (1+4i) = 3+7i; (2+3i) - (1+4i) = 1-1i;
    (2+3i) * (1+4i) = -10+11i; (2+3i) / (1+4i) = 14/17-5/17i.
    """
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let a: complex = complex(2.0, 3.0)
    let b: complex = complex(1.0, 4.0)
    print(a + b)
    print(a - b)
    print(a * b)
    print(a / b)
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3+7i\n1-1i\n-10+11i\n0.8235294117647058-0.29411764705882354i\n"


def test_float_text_is_the_shortest_round_trip(tmp_path: Path) -> None:
    """Float text everywhere, as in docs/examples/01-basics/08-builtins-and-casts.sl."""
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let third: float64 = 1.0 / 3.0
    let sum: float64 = 0.1 + 0.2
    let tenth: float32 = 0.1
    let wide: float64 = float64(tenth)
    let tiny: float64 = 5e-324
    let big: float64 = 1e300
    let zero: float64 = -0.0
    let half: float32 = 0.5
    print(third)
    print(sum)
    print(tenth)
    print(wide)
    print(float32(1.0) / float32(3.0))
    print(tiny)
    print(big)
    print(big * big)
    print(-big * big)
    print(zero)
    print(1000000.0)
    print(123456.7)
    print(0.00001)
    print(string(third))
    print(string(tenth))
    print(`{sum} {tenth}`)
    let values: list[float64] = [0.1, third]
    print(values)
    print([tenth, half])
    print(complex(third, -third))
    print(any(sum, third))
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "0.3333333333333333\n0.30000000000000004\n0.1\n0.10000000149011612\n0.33333334\n5e-324\n1e+300\ninf\n"
        "-inf\n-0\n1e+06\n123456.7\n1e-05\n0.3333333333333333\n0.1\n0.30000000000000004 0.1\n"
        "[0.1, 0.3333333333333333]\n[0.1, 0.5]\n0.3333333333333333-0.3333333333333333i\n"
        "any(0.30000000000000004, 0.3333333333333333)\n"
    )


def test_float_text_at_powers_of_two_and_extremes(tmp_path: Path) -> None:
    """Below a power of two fewer values read back, as in docs/examples/01-basics/08-builtins-and-casts.sl."""
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let a: float64 = 5.9604644775390625e-08
    let b: float64 = 5.684341886080802e-14
    let c: float32 = 1.2379401e27
    print(a)
    print(b)
    print(c)
    print(float32('3.4028235e+38'))
    print(float32('1.17549435e-38'))
    print(float32('1e-45'))
    print(float64('-1.7976931348623157e+308'))
    print(float64('2.2250738585072014e-308'))
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "5.960464477539063e-08\n5.684341886080802e-14\n1.2379401e+27\n3.4028235e+38\n1.1754944e-38\n1e-45\n"
        "-1.7976931348623157e+308\n2.2250738585072014e-308\n"
    )


def test_complex_equality(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let a: complex = complex(1.0, 2.0)
    let b: complex = complex(1.0, 2.0)
    let c: complex = complex(3.0, 4.0)
    print(bool(a == b))
    print(bool(a == c))
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\nfalse\n"


def test_assert_passes(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    assert(true)
    print('ok')
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "ok\n"


def test_assert_fails_and_aborts(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    assert(false)
    print('never')
""",
        "",
    )
    assert result.returncode != 0
    assert "assertion failed" in result.stderr.lower()


def test_assert_runtime_condition(tmp_path: Path) -> None:
    """assert that depends on a runtime value: passes when true, aborts when false."""
    pass_result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let x: int32 = 5
    assert(x > 0)
    print(x)
""",
        "",
    )
    assert pass_result.returncode == 0, pass_result.stderr
    assert pass_result.stdout == "5\n"
    fail_result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let x: int32 = 5
    assert(x > 100)
    print('never')
""",
        "",
    )
    assert fail_result.returncode != 0


def test_for_range_exclusive(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    for i in 0..3:
        print(i)
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n1\n2\n"


def test_for_range_inclusive(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    for i in 0..=3:
        print(i)
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n1\n2\n3\n"


def test_for_range_descending(tmp_path: Path) -> None:
    """Reverse bounds iterate descending; step is inferred as -1."""
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    for i in 3..0:
        print(i)
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n2\n1\n"


def test_for_function_range_one_arg(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    for i in range(3):
        print(i)
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n1\n2\n"


def test_for_function_range_two_args(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    for i in range(2, 5):
        print(i)
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n3\n4\n"


def test_for_function_range_three_args_negative_step(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let neg_two: int32 = 0 - 2
    for i in range(10, 0, neg_two):
        print(i)
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "10\n8\n6\n4\n2\n"


def test_for_list_with_index(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let xs: list[int32] = [10, 20, 30]
    for i, x in xs:
        print(x)
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "10\n20\n30\n"


def test_for_string_chars(tmp_path: Path) -> None:
    """Direct string loops yield Unicode scalar values."""
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    for c in 'abc':
        print(c)
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "a\nb\nc\n"


def test_for_string_chars_decode_unicode_scalars(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    for value in 'Aé🙂':
        print(value)
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "A\né\n🙂\n"


def test_for_break_and_continue_control_flow(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    for i in 0..5:
        if i == 1:
            continue
        if i == 3:
            break
        print(i)
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n2\n"


def test_int8_values_preserve_signed_behavior(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let value: int8 = int8(0 - 42)
    let text: string = string(value)
    print(value)
    print(text)
    print(abs(value))
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "-42\n-42\n42\n"


def test_string_to_int8_rejects_out_of_range_value(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let value: int8 = int8(input())
    print(value)
""",
        "128\n",
    )
    assert result.returncode != 0


def test_inclusive_range_terminates_at_int32_max(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    for value in 2147483647..=2147483647:
        print(value)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2147483647\n"


def test_float_to_int_cast_rejects_out_of_range_value(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let value: int32 = int32(1e10)
    print(value)
""",
    )
    assert result.returncode != 0


def test_float_to_int_cast_accepts_signed_int32_bounds(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    let lower_source: float64 = float64('-2147483648')
    let upper_source: float64 = float64('2147483647')
    let lower: int32 = int32(lower_source)
    let upper: int32 = int32(upper_source)
    print(lower)
    print(upper)
""",
        "",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "-2147483648\n2147483647\n"


def test_float_to_int_cast_rejects_nan_and_infinity(tmp_path: Path) -> None:
    for text in ("nan\n", "inf\n", "-inf\n"):
        result = _run_with_stdin(
            tmp_path,
            """fn main() -> None:
    let source: string = input()
    let value: float64 = float64(source)
    let result: int32 = int32(value)
    print(result)
""",
            text,
        )
        assert result.returncode != 0


def test_abs_int32_minimum_does_not_return_wrong_value(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let minimum: int32 = int32(0 - 2147483647) - 1
    print(abs(minimum))
""",
    )
    assert result.returncode != 0


def test_for_control_flow_works_in_nested_list_loops(tmp_path: Path) -> None:
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let values: list[int32] = [1, 2, 3]
    for outer in values:
        for inner in values:
            if inner == 2:
                continue
            if outer == 3:
                break
            print(inner)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n3\n1\n3\n"


def test_string_arena_handles_repeated_input_allocations(tmp_path: Path) -> None:
    result = _run_with_stdin(
        tmp_path,
        """fn main() -> None:
    for index in range(100):
        let value: string = input()
        print(len(value))
""",
        "x\n" * 100,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n" * 100


def test_loop_with_false_condition_runs_zero_times(tmp_path: Path) -> None:
    """A `loop` whose condition is initially false executes zero times."""
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let x: int32 = 0
    loop x > 0:
        print(1)
    print(2)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n"


def test_loop_condition_re_evaluates_each_iteration(tmp_path: Path) -> None:
    """Conditional `loop` re-evaluates the condition before each iteration."""
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let x: int32 = 3
    loop x > 0:
        print(x)
        x -= 1
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n2\n1\n"


def test_loop_break_terminates_immediately(tmp_path: Path) -> None:
    """Unconditional `loop:` exits on the first `break`."""
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let x: int32 = 0
    loop:
        x += 1
        if x == 3:
            break
    print(x)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n"


def test_loop_continue_rechecks_condition(tmp_path: Path) -> None:
    """`continue` re-evaluates the condition before re-entering the body."""
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let x: int32 = 5
    loop x > 0:
        x -= 1
        if x == 3:
            continue
        print(x)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "4\n2\n1\n0\n"


def test_loop_nested_break_targets_inner_loop_only(tmp_path: Path) -> None:
    """An inner `break` does not exit the outer loop."""
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    for outer in 0..3:
        for inner in 0..3:
            if inner == 2:
                break
            print(inner)
        print(outer)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n1\n0\n0\n1\n1\n0\n1\n2\n"


def test_infinite_loop_with_return_propagates_termination(tmp_path: Path) -> None:
    """An unconditional `loop:` whose body always returns compiles and returns
    the value via the loop body rather than falling through to dead code."""
    result = _run_and_capture(
        tmp_path,
        """fn pick(choice: int32) -> int32:
    loop:
        if choice == 7:
            return 42
        return choice

fn main() -> None:
    print(pick(7))
    print(pick(3))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n3\n"


def test_loop_continue_releases_managed_local_each_iteration(tmp_path: Path) -> None:
    """Managed locals declared before a conditional `continue` must be released
    on both the continue path and the fallthrough path."""
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let x: int32 = 5
    loop x > 0:
        let items: list[int32] = [x]
        if x == 5:
            x := 4
            continue
        x -= 1
""",
    )
    assert result.returncode == 0, result.stderr


def test_loop_break_releases_managed_local_each_iteration(tmp_path: Path) -> None:
    """Managed locals declared before a conditional `break` must be released
    on both the break path and the fallthrough path."""
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let x: int32 = 0
    loop x < 5:
        let items: list[int32] = [x]
        if x == 3:
            break
        x += 1
""",
    )
    assert result.returncode == 0, result.stderr


def test_loop_nested_managed_locals_cleanup(tmp_path: Path) -> None:
    """Nested managed locals inside if branches inside a loop body must be
    released exactly once on every exit path (continue, break, fallthrough)."""
    result = _run_and_capture(
        tmp_path,
        """fn main() -> None:
    let x: int32 = 3
    loop x > 0:
        let outer: list[int32] = [x]
        if x == 3:
            x := 2
            continue
        if x == 1:
            break
        x -= 1
""",
    )
    assert result.returncode == 0, result.stderr
