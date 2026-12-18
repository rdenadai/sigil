from textwrap import dedent

import pytest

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


def test_collection_pipe_requires_transform_adapter() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
        fn double(value: int32) -> int32:
            return value * 2

        fn main() -> None:
            let values: list[int32] = [1, 2]
            let doubled: list[int32] = values |> double
        """
        )

    assert "use transform" in str(error.value)


def test_collection_pipe_requires_to_list_terminal() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
        fn double(value: int32) -> int32:
            return value * 2

        fn main() -> None:
            let values: list[int32] = [1, 2]
            let doubled: list[int32] = values |> double |> collect
        """
        )

    assert error.value.exceptions


def test_qualified_pipe_stage_checks_like_member_call() -> None:
    source = """
        class Scale:
            factor: int32

            fn new(factor: int32) -> Scale:
                self.factor = factor
                return self

            fn apply(self, value: int32) -> int32:
                return value * self.factor

        fn main() -> None:
            let scale = Scale(3)
            let value: VALUE_TYPE = 2 |> scale.apply
        """

    analyze(source.replace("VALUE_TYPE", "int32"))
    with pytest.raises(ExceptionGroup) as error:
        analyze(source.replace("VALUE_TYPE", "string"))

    assert error.value.exceptions
