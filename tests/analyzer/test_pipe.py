from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import ASTType, Parser


def analyze(source: str):
    ast = Parser(Lexer("pipe.sl", dedent(source).splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def test_scalar_pipe_lowers_to_call_expression() -> None:
    result = analyze(
        """
        fn double(value: int32) -> int32:
            return value * 2

        fn main() -> None:
            let result: int32 = 10 |> double
        """
    )

    expression = result["body"][1].children[0].children[0]
    assert expression.type == ASTType.CALL_EXPRESSION
    assert expression.value == "double"


def test_placeholder_pipe_lowers_without_mutating_parser_expression() -> None:
    result = analyze(
        """
        fn main() -> None:
            let result: int32 = 10 |> _ + 5
        """
    )

    expression = result["body"][0].children[0].children[0]
    assert expression.type == ASTType.BINARY_EXPRESSION
    assert expression.children[0].value == "10"


def test_collection_pipe_lowers_to_map_and_infers_element_type() -> None:
    result = analyze(
        """
        fn double(value: int32) -> int32:
            return value * 2

        fn main() -> None:
            let values: list[int32] = [1, 2]
            let doubled: list[int32] = values |> double
        """
    )

    expression = result["body"][1].children[1].children[0]
    assert expression.type == ASTType.CALL_EXPRESSION
    assert expression.value == "map"


def test_collection_pipe_collect_materializes_mapped_result() -> None:
    result = analyze(
        """
        fn double(value: int32) -> int32:
            return value * 2

        fn main() -> None:
            let values: list[int32] = [1, 2]
            let doubled: list[int32] = values |> double |> collect
        """
    )

    expression = result["body"][1].children[1].children[0]
    assert expression.type == ASTType.CALL_EXPRESSION
    assert expression.value == "collect"
