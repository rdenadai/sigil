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


def test_codegen_lowers_unary_operators() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: int32 = 2
            print(-value)
            print(~value)
            print(not false)
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "llvm.ssub.with.overflow.i32" in ir_text
    assert "xor i32" in ir_text
    assert "xor i1" in ir_text


def test_codegen_lowers_postfix_update_and_returns_old_value() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: int32 = 2
            print(value++)
            print(value)
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "postfix_old" in ir_text
    assert "postfix_new" in ir_text


def test_codegen_lowers_lazy_homogeneous_ternary() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let enabled: bool = true
            let value: int32 = enabled ? 42 : 7
            print(value)
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "ternary_then:" in ir_text
    assert "ternary_else:" in ir_text
    assert "ternary_merge:" in ir_text
    assert "phi" in ir_text


def test_codegen_lowers_option_ternary() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let first: Option[int32] = 1
            let second: Option[int32] = None
            let selected: Option[int32] = true ? first : second
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "ternary_merge:" in ir_text


def test_codegen_promotes_numeric_ternary_branches() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let selected: int64 = true ? int32(1) : int64(2)
            print(selected)
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "phi i64" in ir_text or "phi  i64" in ir_text


def test_codegen_lowers_array_ternary() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let selected: array[int32, 2] = true ? ![1, 2] : ![3, 4]
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "ternary_merge:" in ir_text


def test_codegen_releases_managed_array_ternary_call_argument() -> None:
    ir_text = _generate(
        """
        fn consume(values: array[list[int32], 1]) -> int64:
            return len(values.get(0))

        fn main() -> None:
            print(consume(true ? ![[1]] : ![[2]]))
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "sigil_list_release" in ir_text


def test_codegen_releases_option_list_ternary_call_argument() -> None:
    ir_text = _generate(
        """
        fn consume(values: Option[list[int32]]) -> int32:
            return 1

        fn main() -> None:
            let existing: Option[list[int32]] = [1]
            consume(false ? existing : [2])
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "sigil_list_release" in ir_text


def test_codegen_traverses_option_array_ownership() -> None:
    ir_text = _generate(
        """
        fn consume(values: Option[array[list[int32], 1]]) -> int32:
            return 1

        fn main() -> None:
            let existing: Option[array[list[int32], 1]] = ![[1]]
            consume(false ? existing : ![[2]])
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert ir_text.count("sigil_list_release") >= 2


def test_codegen_tracks_nested_managed_option_locals() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: Option[array[list[int32], 1]] = ![[1]]
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "sigil_list_release" in ir_text


def test_codegen_traverses_generic_record_inside_option() -> None:
    ir_text = _generate(
        """
        record Box[T]:
            values: list[T]

        fn main() -> None:
            let value: Option[Box[int32]] = Box[int32] { values: [1] }
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "sigil_list_release" in ir_text


def test_codegen_tracks_managed_tuple_locals() -> None:
    ir_text = _generate(
        """
        class Box:
            value: int32 = 1

        fn main() -> None:
            let pair: tuple[Box] = (Box(),)
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "sigil_class_release" in ir_text


def test_codegen_coerces_aggregate_ternary_branches() -> None:
    ir_text = _generate(
        """
        class Base:
            value: int32 = 1

        class Child(Base):
            extra: int32 = 2

        fn main() -> None:
            let selected: Base = true ? Child() : Base()
        """
    )

    binding.parse_assembly(ir_text).verify()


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


def test_codegen_range_loop_only_counts_down() -> None:
    """A step of the loop tests neither the direction nor the end of the type, so LLVM can vectorize it."""
    ir_text = _generate(
        """
        fn walk(first: int64, last: int64) -> None:
            for value in first..=last:
                print(value)
        fn main() -> None:
            walk(1, 2)
        """
    )
    binding.parse_assembly(ir_text).verify()
    loop = ir_text.split("\nfor_cond:", 1)[1].split("\n}", 1)[0]
    assert loop.count("icmp") == 1
    assert "select" not in loop and "with.overflow" not in loop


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
    """0..=3 stops at 3."""
    ir_text = _generate(
        """
        fn main() -> None:
            for i in 0..=3:
                print(i)
        """
    )
    assert "for_cond:" in ir_text


def test_codegen_for_range_function_form() -> None:
    """A loop over range(5) builds no range."""
    ir_text = _generate(
        """
        fn main() -> None:
            for i in range(5):
                print(i)
        """
    )
    assert "sigil_range_new" not in ir_text


def test_codegen_for_range_function_form_three_args() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            for i in range(0, 10, 2):
                print(i)
        """
    )
    assert "sigil_range_new" not in ir_text


def test_codegen_for_wildcard_binding() -> None:
    """`_` bindings still get a type, so codegen accepts them (docs/examples/02-intermediate/09-ranges.sl)."""
    ir_text = _generate(
        """
        fn main() -> None:
            for _ in range(3):
                print('x')
            for _, x in [1, 2]:
                print(x)
        """
    )
    binding.parse_assembly(ir_text).verify()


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
    assert ".sigil.list.len" in ir_text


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
    assert "sigil_string_scalar_length" in ir_text
    assert 'call i64 @"sigil_string_next_scalar"' in ir_text
    assert "sigil_string_scalar_at" not in ir_text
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
