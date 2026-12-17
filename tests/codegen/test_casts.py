"""Codegen tests for CAST_EXPRESSION and the input builtin.

The parser already produced ASTType.CAST_EXPRESSION for the numeric
casts, but codegen rejected it. The input builtin was registered in the
analyzer but had no lowering. Both are now covered here.
"""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def _generate(source: str) -> str:
    tokens = Lexer("casts.sl", dedent(source).splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    return CodeGenerator(analysis).generate()


def test_codegen_lowers_input_call() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let name: string = input()
        """
    )
    assert 'declare i8* @"sigil_input_line"' in ir_text
    assert 'call i8* @"sigil_input_line"' in ir_text


def test_codegen_lowers_char_identity_without_parsing() -> None:
    ir_text = _generate(
        """
        fn copy(value: char) -> char:
            return char(value)

        fn main() -> None:
            print(copy(c'é'))
        """
    )
    assert "sigil_string_to_scalar" not in ir_text


def test_codegen_lowers_numeric_widening() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let small: int32 = 42
            let big: int64 = int64(small)
        """
    )
    assert "sext" in ir_text


def test_codegen_lowers_numeric_narrowing() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let big: int64 = 42
            let small: int32 = int32(big)
        """
    )
    assert "trunc" in ir_text


def test_codegen_lowers_int_to_float() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let n: int32 = 42
            let f: float64 = float64(n)
        """
    )
    assert "sitofp" in ir_text


def test_codegen_lowers_byte_literal_to_i8_constant() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: byte = b'A'
        """
    )
    assert "i8 65" in ir_text


def test_codegen_converts_complex_components_to_float64() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let integer: int32 = 3
            let fraction: float32 = 4.0
            let value: complex = complex(integer, fraction)
        """
    )
    assert "sitofp" in ir_text
    assert "fpext" in ir_text


def test_codegen_checks_integer_to_byte_range_before_truncation() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: int32 = 42
            let narrowed: byte = byte(value)
        """
    )
    assert "cast_invalid_int" in ir_text
    assert "trunc" in ir_text


def test_codegen_promotes_byte_as_unsigned() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: byte = b'A'
            let widened: float64 = float64(value)
        """
    )
    assert "uitofp" in ir_text


def test_codegen_promotes_byte_arithmetic_to_int32() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: int32 = b'A' + 1
        """
    )
    assert "zext" in ir_text
    assert "llvm.sadd.with.overflow.i32" in ir_text


def test_codegen_widens_byte_as_unsigned_integer() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: byte = b'\\xff'
            let widened: int32 = int32(value)
        """
    )
    assert "zext i8" in ir_text
    assert "sext i8" not in ir_text


def test_codegen_checks_equal_width_int8_to_byte_cast() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: int8 = int8(0 - 1)
            let narrowed: byte = byte(value)
        """
    )
    assert "cast_invalid_int" in ir_text


def test_codegen_lowers_mixed_complex_arithmetic() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: complex = complex(1) + 2
        """
    )
    assert "fadd" in ir_text


def test_codegen_lowers_mixed_complex_equality() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: bool = complex(1) == 1
        """
    )
    assert "fcmp" in ir_text


@pytest.mark.parametrize(
    ("operator", "instruction"),
    [("&", "and i32"), ("|", "or i32"), ("^", "xor i32"), ("<<", "shl i32"), (">>", "lshr i32")],
)
def test_codegen_lowers_byte_bitwise_and_shift_operations(operator: str, instruction: str) -> None:
    ir_text = _generate(
        f"""
        fn main() -> None:
            let value: int32 = b'A' {operator} 1
        """
    )
    assert instruction in ir_text


def test_codegen_lowers_escaped_byte_literals() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            print(b'\\x0a')
            print(b'\\n')
            print(b'\\\\')
        """
    )
    assert ir_text.count("zext i8 10 to i32") == 2
    assert "zext i8 92 to i32" in ir_text


def test_codegen_lowers_integer_power() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: int32 = b'A' ** 2
        """
    )
    assert "llvm.smul.with.overflow.i32" in ir_text


def test_codegen_lowers_float_to_int() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let f: float64 = 3.14
            let n: int32 = int32(f)
        """
    )
    assert "fptosi" in ir_text


def test_codegen_lowers_float_to_float_narrowing() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let d: float64 = 3.14
            let s: float32 = float32(d)
        """
    )
    assert "fptrunc" in ir_text


def test_codegen_lowers_int_to_string_via_runtime() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let s: string = string(42)
        """
    )
    assert "sigil_format_i32" in ir_text


def test_codegen_lowers_float_to_string_via_runtime() -> None:
    """3.14 is float32 by default; the call must dispatch to sigil_format_f32."""
    ir_text = _generate(
        """
        fn main() -> None:
            let s: string = string(3.14)
        """
    )
    assert "sigil_format_f32" in ir_text


def test_codegen_lowers_float64_to_string_via_runtime() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let f: float64 = 3.14
            let s: string = string(f)
        """
    )
    assert "sigil_format_f64" in ir_text


def test_codegen_lowers_bool_to_string_via_runtime() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let s: string = string(true)
        """
    )
    assert "sigil_format_bool" in ir_text


def test_codegen_lowers_string_to_int_via_runtime() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let s: string = '42'
            let n: int32 = int32(s)
        """
    )
    assert "sigil_parse_i32_value" in ir_text


def test_codegen_lowers_string_to_int64_via_runtime() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let s: string = '42'
            let n: int64 = int64(s)
        """
    )
    assert "sigil_parse_i64_value" in ir_text


def test_codegen_lowers_string_to_float_via_runtime() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let s: string = '3.14'
            let f: float64 = float64(s)
        """
    )
    assert "sigil_parse_f64_value" in ir_text


def test_codegen_lowers_string_to_bool_via_runtime() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let s: string = 'true'
            let b: bool = bool(s)
        """
    )
    assert "sigil_parse_bool_value" in ir_text


def test_codegen_lowers_int_to_bool_via_compare() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let n: int32 = 42
            let b: bool = bool(n)
        """
    )
    assert "icmp" in ir_text


def test_codegen_lowers_float_to_bool_via_compare() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let f: float32 = 1.5
            let b: bool = bool(f)
        """
    )
    assert "fcmp" in ir_text


def test_codegen_lowers_string_cast_to_string_is_identity() -> None:
    """string(string_value) lowers to the same pointer; no runtime call."""
    ir_text = _generate(
        """
        fn main() -> None:
            let s: string = 'hello'
            let t: string = string(s)
        """
    )
    assert "sigil_format" not in ir_text


def test_codegen_rejects_cast_complex_to_int() -> None:
    """complex arithmetic is now lowered; complex -> int32 is rejected
    at the analyzer because the int path does not know how to extract a
    complex value."""
    from src.analyzer.schema import SemanticError

    try:
        _generate(
            """
            fn main() -> None:
                let c: complex = complex(1.0, 2.0)
                let n: int32 = int32(c)
            """
        )
    except ExceptionGroup as eg:
        assert any(isinstance(exc, SemanticError) for exc in eg.exceptions)
    else:
        raise AssertionError("SemanticError expected for complex -> int32")


def test_codegen_lowers_byte_cast() -> None:
    """byte(x) stores via trunc; round-trips through a print."""
    ir_text = _generate(
        """
        fn main() -> None:
            let n: int32 = 65
            let b: byte = byte(n)
            print(int32(b))
        """
    )
    assert "trunc" in ir_text


def test_codegen_lowers_int_aliases_int32() -> None:
    """int(x) is an alias for int32(x); emits the same runtime call."""
    ir_text = _generate(
        """
        fn main() -> None:
            let s: string = '7'
            let n: int32 = int(s)
        """
    )
    assert "sigil_parse_i32_value" in ir_text


def test_codegen_lowers_float_alias_float32() -> None:
    """float(x) is an alias for float32(x)."""
    ir_text = _generate(
        """
        fn main() -> None:
            let f: float32 = float(1.5)
        """
    )
    assert "sitofp" not in ir_text
    assert "fptrunc" not in ir_text
    assert "fpext" not in ir_text


def test_codegen_lowers_int8_declaration() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: int8 = int8(42)
        """
    )
    assert "alloca i8" in ir_text


def test_codegen_widens_int8_before_formatting_as_string() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: int8 = 42
            let text: string = string(value)
        """
    )
    assert "sext" in ir_text
    assert 'call i8* @"sigil_format_i32"' in ir_text


def test_codegen_parses_int8_through_i32_runtime_abi() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let raw: string = '42'
            let value: int8 = int8(raw)
        """
    )
    assert 'declare i32 @"sigil_parse_i32_value"' in ir_text
    assert "trunc" in ir_text


def test_codegen_guards_string_to_int8_range() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let raw: string = '128'
            let value: int8 = int8(raw)
        """
    )
    assert "cast_int_below_min" in ir_text
    assert "cast_int_at_max" in ir_text


def test_codegen_guards_out_of_range_float_to_int_cast() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: int32 = int32(1e10)
        """
    )
    assert 'call void @"llvm.trap"()' in ir_text


def test_codegen_uses_unsigned_conversion_for_float_to_byte() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: byte = byte(255.0)
        """
    )
    assert "fptoui" in ir_text
    assert "fptosi" not in ir_text
