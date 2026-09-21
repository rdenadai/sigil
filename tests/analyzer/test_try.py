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
