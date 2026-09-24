from textwrap import dedent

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
