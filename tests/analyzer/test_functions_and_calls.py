from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    ast = Parser(Lexer("functions.sl", dedent(source).splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def test_forward_function_call_is_resolved() -> None:
    result = analyze(
        """
        fn main() -> None:
            let value: int32 = add(1, 2)

        fn add(left: int32, right: int32) -> int32:
            return left + right
        """
    )

    assert result["body"]


def test_unknown_function_call_is_semantic_error() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let value = missing(1)
            """
        )

    assert any(isinstance(item, SemanticError) for item in error.value.exceptions)


def test_function_argument_type_mismatch_is_reported() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let value: int32 = add('one', 2)

            fn add(left: int32, right: int32) -> int32:
                return left + right
            """
        )

    assert any(isinstance(item, TypeMismatchError) for item in error.value.exceptions)


def test_non_none_function_requires_return_on_all_paths() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn missing() -> int32:
                let value: int32 = 1
            """
        )

    assert any("must return" in str(item) for item in error.value.exceptions)


def test_generic_collection_parameter_is_type_checked() -> None:
    result = analyze(
        """
        fn first(values: list[int32]) -> int32:
            return values.get(0)

        fn main() -> None:
            let value: int32 = first([1, 2])
        """
    )

    assert result["diagnostics"] == []
