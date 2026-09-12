from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    ast = Parser(Lexer("match.sl", dedent(source).splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def test_match_expression_unifies_arm_result_types() -> None:
    result = analyze(
        """
        fn main() -> None:
            let value: int32 = 1
            let label: string = match value:
                1 => 'one'
                _ => 'other'
        """
    )

    declaration = result["body"][0].children[1]
    assert str(result["node_types"][id(declaration)]) == "string"


def test_match_guard_requires_bool() -> None:
    source = """
    fn main() -> None:
        let value: int32 = 1
        let label = match value:
            1 if 1 => 'one'
            _ => 'other'
    """

    try:
        analyze(source)
    except ExceptionGroup as error:
        assert any("bool" in str(item) for item in error.exceptions)
    else:
        raise AssertionError("expected semantic error")


def test_struct_pattern_checks_class_fields() -> None:
    analyze(
        """
        class Point:
            x: int32 = 1

        fn classify(value: Point) -> int32:
            return match value:
                Point{x} => x
                _ => 0
        """
    )


def test_range_binding_is_visible_to_guard_and_arm() -> None:
    analyze(
        """
        fn classify(value: int32) -> string:
            return match value:
                1..=10 as number if number % 2 == 0 => 'even'
                _ => 'other'
        """
    )
