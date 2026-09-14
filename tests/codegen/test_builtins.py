"""Codegen tests for the built-in functions.

Each test lowers a small program that exercises one builtin and inspects
the resulting LLVM IR for the expected runtime call or intrinsic.
"""

from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def _generate(source: str) -> str:
    tokens = Lexer("builtins.sl", dedent(source).splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    return CodeGenerator(analysis).generate()


def test_codegen_lowers_print_int32() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            print(42)
        """
    )
    assert 'declare void @"sigil_print_i32"' in ir_text
    assert 'call void @"sigil_print_i32"(i32 42)' in ir_text


def test_codegen_lowers_print_int64() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: int64 = 42
            print(value)
        """
    )
    assert 'declare void @"sigil_print_i64"' in ir_text


def test_codegen_lowers_print_float32_and_float64() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let f: float32 = 1.5
            let d: float64 = 2.5
            print(f)
            print(d)
        """
    )
    assert "sigil_print_f32" in ir_text
    assert "sigil_print_f64" in ir_text


def test_codegen_lowers_print_string() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            print('hello')
        """
    )
    assert 'declare void @"sigil_print_string"' in ir_text
    assert "sigil_print_string" in ir_text


def test_codegen_lowers_print_bool() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            print(true)
        """
    )
    assert "sigil_print_bool" in ir_text


def test_codegen_lowers_len_string_via_strlen() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let n: int32 = len('hello')
        """
    )
    assert 'declare i64 @"strlen"' in ir_text
    assert "call i64 @" in ir_text and "strlen" in ir_text


def test_codegen_lowers_len_list_via_struct_field() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let xs: list[int32] = [1, 2, 3]
            let n: int32 = len(xs)
        """
    )
    assert "getelementptr" in ir_text
    assert "sigil.list.i32" in ir_text
    assert "load" in ir_text


def test_codegen_lowers_len_map_via_struct_field() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let m: map[string, int32] = {'a': 1}
            let n: int32 = len(m)
        """
    )
    assert "sigil.map.string.i32" in ir_text


def test_codegen_lowers_abs_int32_to_intrinsic() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let v: int32 = abs(7)
        """
    )
    assert "llvm.abs.i32" in ir_text


def test_codegen_lowers_abs_int64_to_intrinsic() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let x: int64 = 7
            let v: int64 = abs(x)
        """
    )
    assert "llvm.abs.i64" in ir_text


def test_codegen_lowers_abs_float_to_fabs() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let f: float32 = 1.5
            let v: float32 = abs(f)
        """
    )
    assert "llvm.fabs.f32" in ir_text


def test_codegen_lowers_min_int_via_icmp_select() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let v: int32 = min(3, 7)
        """
    )
    assert "icmp" in ir_text
    assert "select" in ir_text


def test_codegen_lowers_max_float_via_intrinsic() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let a: float32 = 1.5
            let b: float32 = 0.5
            let v: float32 = max(a, b)
        """
    )
    assert "llvm.maxnum.f32" in ir_text


def test_codegen_lowers_min_double_via_intrinsic() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let a: float64 = 1.5
            let b: float64 = 0.5
            let v: float64 = min(a, b)
        """
    )
    assert "llvm.minnum.f64" in ir_text


def test_codegen_rejects_min_mixed_types() -> None:
    from src.codegen.codegen import CodegenError

    try:
        _generate(
            """
            fn main() -> None:
                let v: int32 = min(3, 0.5)
            """
        )
    except CodegenError as exc:
        assert "min/max" in str(exc)
    else:
        raise AssertionError("CodegenError expected for mismatched min args")
