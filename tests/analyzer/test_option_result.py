from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import TypeMismatchError
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    ast = Parser(Lexer("option-result.sl", dedent(source).splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def test_none_is_valid_option_value() -> None:
    result = analyze(
        """
        fn main() -> None:
            let value: Option[int32] = None
        """
    )

    declaration = result["body"][0].children[0]
    assert str(result["node_types"][id(declaration)]) == "Option[int32]"


def test_none_is_rejected_by_non_optional_type() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let value: int32 = None
            """
        )

    assert any(isinstance(item, TypeMismatchError) for item in error.value.exceptions)


def test_ok_constructor_matches_result_return_type() -> None:
    result = analyze(
        """
        fn compute() -> Result[int32, string]:
            return Ok(1)
        """
    )

    assert result["body"]


@pytest.mark.parametrize(
    "expression",
    ["Ok('bad')", "Err(1)"],
)
def test_result_constructor_rejects_payload_for_wrong_arm(expression: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            fn compute() -> Result[int32, string]:
                return {expression}
            """
        )

    assert any(isinstance(item, TypeMismatchError) for item in error.value.exceptions)


@pytest.mark.parametrize("expression", ["Err()", "Err('a', 'b')"])
def test_err_constructor_requires_one_argument(expression: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            fn compute() -> Result[int32, string]:
                return {expression}
            """
        )

    assert "expects one argument" in str(error.value)
