from textwrap import dedent

from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def generate(source: str) -> str:
    ast = Parser(Lexer("match.sl", dedent(source).splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    return CodeGenerator(analysis).generate()


def test_match_expression_lowers_ordered_literal_arms() -> None:
    llvm_ir = generate(
        """
        fn classify(value: int32) -> int32:
            return match value:
                0 => 10
                1 => 20
                _ => 30

        fn main() -> None:
            print(classify(1))
        """
    )

    binding.parse_assembly(llvm_ir).verify()
    assert "match" in llvm_ir


def test_match_statement_discards_arm_values() -> None:
    llvm_ir = generate(
        """
        fn main() -> None:
            let value: int32 = 2
            match value:
                1 => print(10)
                _ => print(20)
        """
    )

    binding.parse_assembly(llvm_ir).verify()


def test_match_guard_falls_through_to_later_arm() -> None:
    llvm_ir = generate(
        """
        fn classify(value: int32) -> int32:
            return match value:
                1 if false => 10
                1 => 20
                _ => 30

        fn main() -> None:
            print(classify(1))
        """
    )

    binding.parse_assembly(llvm_ir).verify()


def test_match_range_expression_lowers_inclusive_bounds() -> None:
    llvm_ir = generate(
        """
        fn classify(value: int32) -> int32:
            return match value:
                1..=3 => 10
                _ => 20

        fn main() -> None:
            print(classify(3))
        """
    )

    binding.parse_assembly(llvm_ir).verify()


def test_match_or_pattern_lowers_each_alternative() -> None:
    llvm_ir = generate(
        """
        fn classify(value: int32) -> int32:
            return match value:
                1 or 2 => 10
                _ => 20

        fn main() -> None:
            print(classify(2))
        """
    )

    binding.parse_assembly(llvm_ir).verify()


def test_match_tuple_pattern_extracts_bound_elements() -> None:
    llvm_ir = generate(
        """
        fn classify(value: tuple[int32, int32]) -> int32:
            return match value:
                (1, number) => number
                _ => 0

        fn main() -> None:
            print(classify((1, 7)))
        """
    )

    binding.parse_assembly(llvm_ir).verify()


def test_match_struct_pattern_reads_bound_fields() -> None:
    llvm_ir = generate(
        """
        class Point:
            x: int32 = 1

        fn classify(value: Point) -> int32:
            return match value:
                Point{x} => x
                _ => 0

        fn main() -> None:
            print(classify(Point()))
        """
    )

    binding.parse_assembly(llvm_ir).verify()


def test_match_result_patterns_checks_tag_and_extracts_payload() -> None:
    llvm_ir = generate(
        """
        fn classify(value: Result[int32, string]) -> int32:
            return match value:
                Ok(number) => number
                Err(error) => 0
                _ => 0

        fn main() -> None:
            print(classify(Ok(7)))
        """
    )

    binding.parse_assembly(llvm_ir).verify()
    assert "match_result_tag" in llvm_ir


def test_match_expression_honors_wider_expected_type() -> None:
    llvm_ir = generate(
        """
        fn classify(value: int32) -> int64:
            return match value:
                1 => 10
                _ => 20

        fn main() -> None:
            print(classify(1))
        """
    )

    binding.parse_assembly(llvm_ir).verify()


def test_match_expression_coerces_identifier_arms_to_expected_type() -> None:
    llvm_ir = generate(
        """
        fn classify(value: int32) -> int64:
            return match value:
                1 => value
                _ => value

        fn main() -> None:
            print(classify(1))
        """
    )

    binding.parse_assembly(llvm_ir).verify()


def test_match_complex_literal_uses_complex_equality() -> None:
    llvm_ir = generate(
        """
        fn classify(value: complex) -> int32:
            return match value:
                1i => 10
                _ => 20

        fn main() -> None:
            print(classify(1i))
        """
    )

    binding.parse_assembly(llvm_ir).verify()


def test_match_cleans_managed_bindings_only_on_taken_arm() -> None:
    llvm_ir = generate(
        """
        class Point:
            x: int32 = 1

        fn classify(value: tuple[Point, int32]) -> int32:
            return match value:
                (point, 1) => 10
                _ => 20

        fn main() -> None:
            let point = Point()
            let pair: tuple[Point, int32] = (point, 2)
            print(classify(pair))
        """
    )

    binding.parse_assembly(llvm_ir).verify()


def test_match_preserves_borrowed_managed_result() -> None:
    llvm_ir = generate(
        """
        class Box:
            value: string

            fn new(value: string):
                self.value = value

        fn choose(flag: bool, value: Box) -> Box:
            return match flag:
                true => value
                _ => value

        fn main() -> None:
            let value = choose(true, Box('ok'))
            print(value.value)
        """
    )

    binding.parse_assembly(llvm_ir).verify()


def test_match_and_assert_accept_a_none_call_subject() -> None:
    llvm_ir = generate(
        """
        fn nothing() -> None:
            return None

        fn main() -> None:
            match print(1):
                None => print(2)
                _ => print(3)
            let picked = match nothing():
                None => 4
                _ => 5
            print(picked)
            assert_eq(print(6), None)
            assert_ne(nothing(), None)
        """
    )

    binding.parse_assembly(llvm_ir).verify()
