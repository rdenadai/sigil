"""Codegen tests for the caveat closures (byte, complex arithmetic,
assert statement, FOR_STATEMENT lowering, and the range() builtin)."""

from textwrap import dedent

from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def _generate(source: str) -> str:
    tokens = Lexer("cav.sl", dedent(source).splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    return CodeGenerator(analysis).generate()


def test_codegen_byte_roundtrip() -> None:
    """byte(x) lowers via trunc to i8."""
    ir_text = _generate(
        """
        fn main() -> None:
            let n: int32 = 65
            let b: byte = byte(n)
            print(int32(b))
        """
    )
    assert "trunc" in ir_text


def test_codegen_lowers_break_and_continue_in_for_loop() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            for value in range(3):
                if value == 1:
                    continue
                if value == 2:
                    break
                print(value)
        """
    )
    assert 'br label %"for_step"' in ir_text
    assert 'br label %"for_exit"' in ir_text


def test_codegen_handles_managed_local_in_empty_loop() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            for value in range(0):
                let values: list[int32] = [value]
        """
    )
    binding.parse_assembly(ir_text).verify()


def test_codegen_exits_after_inclusive_range_endpoint_overflow() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            for value in 2147483647..=2147483647:
                print(value)
        """
    )
    binding.parse_assembly(ir_text).verify()
    assert 'br i1 %"for_step_overflow", label %"for_exit", label %"for_step_next"' in ir_text


def test_codegen_complex_add() -> None:
    """complex + complex extracts real and imag parts before fadd."""
    ir_text = _generate(
        """
        fn main() -> None:
            let a: complex = complex(1.0, 2.0)
            let b: complex = complex(3.0, 4.0)
            print(a + b)
        """
    )
    assert "fadd" in ir_text
    assert "sigil.complex" in ir_text


def test_codegen_complex_multiply() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let a: complex = complex(1.0, 2.0)
            let b: complex = complex(3.0, 4.0)
            print(a * b)
        """
    )
    assert "fmul" in ir_text


def test_codegen_complex_divide_guards_zero() -> None:
    """Division by zero lowers to llvm.trap, not silent NaN."""
    ir_text = _generate(
        """
        fn main() -> None:
            let a: complex = complex(1.0, 1.0)
            let b: complex = complex(0.0, 0.0)
            print(a / b)
        """
    )
    assert "llvm.trap" in ir_text
    assert "fdiv" in ir_text


def test_codegen_complex_equality() -> None:
    """complex == compares both real and imag."""
    ir_text = _generate(
        """
        fn main() -> None:
            let a: complex = complex(1.0, 2.0)
            let b: complex = complex(1.0, 2.0)
            print(bool(a == b))
        """
    )
    assert "fcmp" in ir_text
    assert "and " in ir_text or "and_" in ir_text


def test_codegen_assert_statement_passes() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            assert(true)
        """
    )
    assert "sigil_assert_fail" in ir_text


def test_codegen_for_range_exclusive() -> None:
    """for i in 0..3 lowers the four-block loop header."""
    ir_text = _generate(
        """
        fn main() -> None:
            for i in 0..3:
                print(i)
        """
    )
    assert "for_cond:" in ir_text
    assert "for_body:" in ir_text
    assert "for_step:" in ir_text
    assert "for_exit:" in ir_text


def test_codegen_for_range_inclusive() -> None:
    """0..=3 stops at 3 (inclusive bound increments stop by 1)."""
    ir_text = _generate(
        """
        fn main() -> None:
            for i in 0..=3:
                print(i)
        """
    )
    assert "for_cond:" in ir_text


def test_codegen_for_range_function_form() -> None:
    """range(5) constructs an inline sigil.range struct."""
    ir_text = _generate(
        """
        fn main() -> None:
            for i in range(5):
                print(i)
        """
    )
    assert "sigil.range" in ir_text


def test_codegen_for_range_function_form_three_args() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            for i in range(0, 10, 2):
                print(i)
        """
    )
    assert "sigil.range" in ir_text


def test_codegen_for_list_iteration() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let xs: list[int32] = [1, 2, 3]
            for x in xs:
                print(x)
        """
    )
    assert "for_cond:" in ir_text
    assert "sigil_list_i32_len" in ir_text


def test_codegen_for_two_iterators_over_list() -> None:
    """for idx, val in list: binds index and value."""
    ir_text = _generate(
        """
        fn main() -> None:
            let xs: list[int32] = [10, 20]
            for i, x in xs:
                print(x)
        """
    )
    assert "for_cond:" in ir_text
    assert "for_body:" in ir_text


def test_codegen_for_string_iteration() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            for c in 'abc':
                print(c)
        """
    )
    assert "strlen" in ir_text
    assert "for_cond:" in ir_text


def test_codegen_lowers_conditional_loop_in_main() -> None:
    """`loop x > 0:` lowers a condition block that branches to body or exit."""
    ir_text = _generate(
        """
        fn main() -> None:
            let x: int32 = 3
            loop x > 0:
                x -= 1
        """
    )
    binding.parse_assembly(ir_text).verify()
    assert "loop_cond:" in ir_text
    assert "loop_body:" in ir_text
    assert "loop_exit:" in ir_text


def test_codegen_lowers_unconditional_loop_in_function() -> None:
    """Infinite loop in a function lowers without condition block."""
    ir_text = _generate(
        """
        fn count() -> int32:
            let counter: int32 = 0
            loop:
                if counter == 5:
                    return counter
                counter += 1
            return counter
        """
    )
    binding.parse_assembly(ir_text).verify()
    assert "loop_body:" in ir_text
    assert "loop_exit:" in ir_text
    assert "loop_cond:" not in ir_text


def test_codegen_break_inside_loop_targets_loop_exit() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            loop:
                break
        """
    )
    binding.parse_assembly(ir_text).verify()
    assert 'br label %"loop_exit"' in ir_text


def test_codegen_continue_inside_loop_targets_loop_cond() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let x: int32 = 3
            loop x > 0:
                if x == 1:
                    continue
                x -= 1
        """
    )
    binding.parse_assembly(ir_text).verify()
    assert 'br label %"loop_cond"' in ir_text


def test_codegen_loop_handles_managed_local_in_body() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let x: int32 = 1
            loop x > 0:
                let items: list[int32] = [x]
                x -= 1
        """
    )
    binding.parse_assembly(ir_text).verify()
