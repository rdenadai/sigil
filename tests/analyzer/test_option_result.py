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


def test_unit_result_accepts_none_success_payload() -> None:
    result = analyze(
        """
        fn complete() -> Result[None, string]:
            return Ok(None)
        """
    )

    assert result["body"]


def test_main_accepts_pipeline_result() -> None:
    result = analyze(
        """
        fn main() -> Result[None, PipelineError]:
            return Ok(None)
        """
    )

    assert result["body"]


def test_main_rejects_non_pipeline_result_error() -> None:
    with pytest.raises(ExceptionGroup):
        analyze(
            """
            fn main() -> Result[None, string]:
                return Ok(None)
            """
        )


def test_main_rejects_non_unit_pipeline_result() -> None:
    with pytest.raises(ExceptionGroup):
        analyze(
            """
            fn main() -> Result[int32, PipelineError]:
                return Ok(1)
            """
        )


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


def test_result_patterns_select_the_result_member_of_an_option() -> None:
    # Coverage program: docs/examples/03-advanced/15f-union-patterns.sl
    analyze(
        """
        fn show(value: Option[Result[int32, string]]) -> int32:
            return match value:
                None => 0
                Ok(number) => number
                Err(text) => len(text)
                _ => -1
        """
    )


def test_result_pattern_on_an_option_without_result_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn show(value: Option[int32]) -> int32:
                return match value:
                    Ok(number) => number
                    _ => 0
            """
        )

    assert "a Result pattern matches no member of Option[int32]" in str(error.value.exceptions[0])
