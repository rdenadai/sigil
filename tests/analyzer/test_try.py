from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def test_try_unwraps_result_inside_result_function() -> None:
    source = dedent(
        """
        fn parse_value() -> Result[int32, string]:
            return Ok(1)

        fn compute() -> Result[int32, string]:
            let value: int32 = try parse_value()
            return Ok(value)
        """
    )
    ast = Parser(Lexer("try.sl", source.splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["body"]


def test_try_provides_result_context_to_ok_constructor() -> None:
    source = dedent(
        """
        fn compute() -> Result[int32, string]:
            let value: int32 = try Ok(1)
            return Ok(value)
        """
    )
    ast = Parser(Lexer("try-ok.sl", source.splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["body"]


def test_result_match_patterns_bind_success_and_error_payloads() -> None:
    source = dedent(
        """
        fn classify(value: Result[int32, string]) -> int32:
            return match value:
                Ok(number) => number
                Err(error) => 0
                _ => 0
        """
    )
    ast = Parser(Lexer("result-match.sl", source.splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["body"]


def test_try_statement_binds_error_and_analyzes_finally() -> None:
    source = dedent(
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('bad')
                return Ok(value)
            catch Err(error):
                return Ok(0)
            finally:
                let finished: string = 'yes'
        """
    )
    ast = Parser(Lexer("try-statement.sl", source.splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["body"]


@pytest.mark.parametrize(("returns", "fallback"), [("int32", "return -1"), ("None", "return None")])
@pytest.mark.parametrize("pattern", ["e", "_", "Err(e)"])
def test_catch_outside_a_result_function_is_rejected(returns: str, fallback: str, pattern: str) -> None:
    # Coverage program: docs/examples/03-advanced/17-result-and-try.sl
    source = dedent(
        f"""
        fn value(q: int32) -> {returns}:
            try:
                print(q)
            catch {pattern}:
                {fallback}
            {fallback}
        """
    )
    ast = Parser(Lexer("catch.sl", source.splitlines()).tokenize()).parse()

    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()

    assert "catch requires the enclosing function to return Result" in str(error.value.exceptions[0])


def test_result_match_is_exhaustive_without_wildcard() -> None:
    source = dedent(
        """
        fn classify(value: Result[int32, string]) -> int32:
            return match value:
                Ok(number) => number
                Err(error) => 0
        """
    )
    ast = Parser(Lexer("result-match.sl", source.splitlines()).tokenize()).parse()
    assert SemanticAnalyzer(ast).analyze()["body"]


@pytest.mark.parametrize("arms", ["Ok(number) if false => number\n        Err(error) => 0", "Ok(number) => number"])
def test_result_match_requires_unconditional_complete_coverage(arms: str) -> None:
    source = "fn classify(value: Result[int32, string]) -> int32:\n    return match value:\n        " + arms + "\n"
    ast = Parser(Lexer("result-match.sl", source.splitlines()).tokenize()).parse()
    with pytest.raises(ExceptionGroup, match="Semantic"):
        SemanticAnalyzer(ast).analyze()
