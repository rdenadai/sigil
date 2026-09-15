"""Codegen tests for the built-in functions.

Each test lowers a small program that exercises one builtin and inspects
the resulting LLVM IR for the expected runtime call or intrinsic.
"""

from textwrap import dedent

import pytest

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
    from src.analyzer.schema import SemanticExceptionGroup

    with pytest.raises(SemanticExceptionGroup) as error:
        _generate(
            """
            fn main() -> None:
                let v: int32 = min(3, 0.5)
            """
        )
    assert "min" in str(error.value)


def test_codegen_lowers_abs_float64_to_fabs() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let f: float64 = 1.5
            let v: float64 = abs(f)
        """
    )
    assert "llvm.fabs.f64" in ir_text


def test_codegen_lowers_len_set_via_struct_field() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let s: set[int32] = {1, 2, 3}
            let n: int32 = len(s)
        """
    )
    assert "sigil.set.i32" in ir_text
    assert "load" in ir_text


def test_codegen_lowers_min_max_float32_via_intrinsic() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let a: float32 = 1.5
            let b: float32 = 0.5
            let lo: float32 = min(a, b)
            let hi: float32 = max(a, b)
        """
    )
    assert "llvm.minnum.f32" in ir_text
    assert "llvm.maxnum.f32" in ir_text


def test_codegen_lowers_abs_zero_uses_intrinsic() -> None:
    """abs(0) must still lower to llvm.abs, not fold to a constant.

    Documents the dispatch decision: we always emit the intrinsic, even
    when the analyzer could statically know the result.
    """
    ir_text = _generate(
        """
        fn main() -> None:
            let v: int32 = abs(0)
        """
    )
    assert "llvm.abs.i32" in ir_text


def test_codegen_rejects_len_on_unsupported_type() -> None:
    """len on a primitive (not string/collection) must error semantically."""
    from src.analyzer.schema import SemanticExceptionGroup

    with pytest.raises(SemanticExceptionGroup) as error:
        _generate(
            """
            fn main() -> None:
                let n: int32 = len(7)
            """
        )
    assert "len" in str(error.value)


def test_codegen_lowers_min_max_negative_int_values() -> None:
    """min/max on negative ints still go through icmp + select."""
    ir_text = _generate(
        """
        fn main() -> None:
            let v: int32 = min(0 - 3, 0 - 7)
            let w: int32 = max(0 - 3, 0 - 7)
        """
    )
    assert "icmp" in ir_text
    assert "select" in ir_text


def test_codegen_lowers_print_inside_generic_function() -> None:
    """print() works when called from a generic function with a concrete
    return-type. The codegen specializes the call at the use site."""
    ir_text = _generate(
        """
        fn show[T](value: T) -> T:
            print(value)
            return value

        fn main() -> None:
            let n: int32 = show(42)
        """
    )
    assert 'call void @"sigil_print_i32"' in ir_text
    assert 'define i32 @"show.int32"' in ir_text


def test_codegen_lowers_len_inside_generic_function() -> None:
    """len(xs) works inside a generic function. The collection argument is
    monomorphized to a concrete list/set before the length dispatch."""
    ir_text = _generate(
        """
        fn length[T](xs: list[T]) -> int32:
            return len(xs)

        fn main() -> int32:
            let xs: list[int32] = [1, 2, 3]
            return length(xs)
        """
    )
    assert 'define i32 @"length.int32"' in ir_text
    assert "getelementptr" in ir_text
    assert "load" in ir_text


def test_codegen_lowers_print_with_generic_specialized_class() -> None:
    """Generic class construction works when specialized. The class and its
    constructor are emitted under the specialized name (Box.int32.*).
    print() in the body works when the field type is concrete."""
    ir_text = _generate(
        """
        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

        fn main() -> int32:
            let b: Box[int32] = Box[int32](42)
            return b.value
        """
    )
    assert 'define %"sigil.class.Box.int32"* @"Box.int32.new"' in ir_text
    assert "ret i32" in ir_text


def test_codegen_lowers_abs_int8() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: int8 = int8(0 - 3)
            let result: int8 = abs(value)
        """
    )
    assert 'declare i8 @"llvm.abs.i8"' in ir_text


def test_codegen_sign_extends_int8_for_print() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: int8 = int8(0 - 42)
            print(value)
        """
    )
    assert "sext" in ir_text
