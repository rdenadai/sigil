from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src import diagnostics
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


def test_or_pattern_requires_same_bindings_in_each_alternative() -> None:
    source = """
    fn classify(value: int32) -> string:
        return match value:
            (1 as first) or (2 as second) => 'value'
            _ => 'other'
    """

    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert any("same bindings" in str(item) for item in error.value.exceptions)


def test_match_rejects_duplicate_bindings_in_one_pattern() -> None:
    source = """
    fn classify(value: tuple[int32, int32]) -> int32:
        return match value:
            (number, number) => number
            _ => 0
    """

    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert any("bound more than once" in str(item) for item in error.value.exceptions)


def test_match_rejects_duplicate_struct_fields() -> None:
    source = """
    class Point:
        x: int32 = 1

    fn classify(value: Point) -> int32:
        return match value:
            Point{x: 1, x: 2} => 1
            _ => 0
    """

    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert any("appears more than once" in str(item) for item in error.value.exceptions)


def test_match_rejects_non_integer_range_endpoints() -> None:
    source = """
    fn classify(value: int32, start: int32) -> int32:
        return match value:
            -start..=2 => 1
            _ => 0
    """

    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert any("range endpoints" in str(item) for item in error.value.exceptions)
    assert diagnostics.build_diagnostic(error.value.exceptions[0], "match.sl")["code"] == "type-mismatch"


def test_match_rejects_irrefutable_pattern_before_later_arm() -> None:
    source = """
    fn classify(value: int32) -> int32:
        return match value:
            number => number
            1 => 1
            _ => 0
    """

    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert any("unreachable" in str(item) for item in error.value.exceptions)


def test_match_rejects_descending_range_pattern() -> None:
    source = """
    fn classify(value: int32) -> int32:
        return match value:
            5..=1 => 1
            _ => 0
    """

    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert any("must not exceed" in str(item) for item in error.value.exceptions)
    assert diagnostics.build_diagnostic(error.value.exceptions[0], "match.sl")["code"] == "type-mismatch"
