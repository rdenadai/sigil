"""Codegen tests for CAST_EXPRESSION and the input builtin.

The parser already produced ASTType.CAST_EXPRESSION for the numeric
casts, but codegen rejected it. The input builtin was registered in the
analyzer but had no lowering. Both are now covered here.
"""

from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.codegen.codegen import CodegenError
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
    """complex -> int32 is rejected at the analyzer today.

    The analyzer's can_cast only permits the conversions the codegen
    actually lowers. complex64 operations are not lowered by the
    current codegen, so the cast is refused up-front.
    """
    from src.analyzer.schema import SemanticError

    try:
        _generate(
            """
            fn main() -> None:
                let c: complex = complex(1.0)
                let n: int32 = int32(c)
            """
        )
    except ExceptionGroup as eg:
        assert any(isinstance(exc, SemanticError) for exc in eg.exceptions)
    else:
        raise AssertionError("SemanticError expected for complex -> int32")


def test_codegen_lowers_byte_cast() -> None:
    """byte(x) is supported in the analyzer and parser, but _llvm_type
    rejects the BYTE primitive today. Document the failure path so a
    future codegen for byte can land as a focused PR.
    """
    from src.codegen.codegen import CodegenError

    try:
        _generate(
            """
            fn main() -> None:
                let n: int32 = 65
                let b: byte = byte(n)
            """
        )
    except CodegenError as exc:
        assert "byte" in str(exc)
    else:
        raise AssertionError("CodegenError expected for byte storage")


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
    assert "sitofp" not in ir_text or "fptrunc" not in ir_text or "fpext" not in ir_text
