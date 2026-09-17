from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import FunctionType, INT32, STRING, can_assign
from src.lexer import Lexer
from src.parser import Parser


def test_parameterized_callable_checks_signature() -> None:
    source = dedent(
        """
        fn add(left: int32, right: int32) -> int32:
            return left + right

        fn main() -> None:
            let operation: Callable[int32, int32, int32] = add
            let value: int32 = operation(1, 2)
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("callable_types.sl", source.splitlines()).tokenize()).parse()).analyze()
    operation = next(scope.symbols["operation"] for scope in analysis["scopes"] if "operation" in scope.symbols)

    assert isinstance(operation.type, FunctionType)
    assert operation.type.parameters == analysis["symbols"]["add"].type.parameters


def test_typed_hof_accepts_named_function_and_lambda_values() -> None:
    source = dedent(
        """
        fn apply(operation: Callable[int32, int32]) -> int32:
            return operation(1)

        fn add(value: int32) -> int32:
            return value + 1

        fn main() -> None:
            let first: int32 = apply(add)
            let second: int32 = apply(lambda value: int32 -> int32 => value + 1)
        """
    )

    result = SemanticAnalyzer(Parser(Lexer("typed_hof.sl", source.splitlines()).tokenize()).parse()).analyze()
    assert result["diagnostics"] == []


def test_typed_hof_rejects_wrong_callable_signature() -> None:
    source = dedent(
        """
        fn apply(operation: Callable[int32, int32]) -> int32:
            return operation(1)

        fn wrong(value: string) -> int32:
            return 1

        fn main() -> None:
            let value: int32 = apply(wrong)
        """
    )

    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(Parser(Lexer("typed_hof.sl", source.splitlines()).tokenize()).parse()).analyze()

    assert any("expects callable" in str(item).lower() for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("actual_signature", "expected_signature"),
    [("int32", "Callable[int64, int32]"), ("int32", "Callable[int32, float64]")],
)
def test_typed_callable_rejects_numeric_signature_widening(actual_signature: str, expected_signature: str) -> None:
    source = dedent(
        f"""
        fn operation(value: int32) -> {actual_signature}:
            return value

        fn main() -> None:
            let selected: {expected_signature} = operation
        """
    )

    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(Parser(Lexer("exact_callable.sl", source.splitlines()).tokenize()).parse()).analyze()

    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)


def test_function_type_compatibility_is_structural_even_with_same_name() -> None:
    expected = FunctionType("callable", (INT32,), INT32)
    actual = FunctionType("callable", (STRING,), INT32)

    assert not can_assign(expected, actual)


def test_typed_hof_contextualizes_untyped_lambda_argument() -> None:
    source = dedent(
        """
        fn apply(operation: Callable[int32, int32]) -> int32:
            return operation(1)

        fn main() -> None:
            let value: int32 = apply(lambda value => value + 1)
        """
    )

    result = SemanticAnalyzer(Parser(Lexer("untyped_lambda_hof.sl", source.splitlines()).tokenize()).parse()).analyze()
    assert result["diagnostics"] == []


def test_typed_hof_accepts_capturing_lambda() -> None:
    source = dedent(
        """
        fn apply(operation: Callable[int32, int32]) -> int32:
            return operation(1)

        fn main() -> None:
            let offset: int32 = 2
            let value: int32 = apply(lambda value: int32 -> int32 => value + offset)
        """
    )

    result = SemanticAnalyzer(Parser(Lexer("capturing_hof.sl", source.splitlines()).tokenize()).parse()).analyze()
    assert result["diagnostics"] == []


def test_hof_can_return_named_function_or_lambda() -> None:
    source = dedent(
        """
        fn increment(value: int32) -> int32:
            return value + 1

        fn named() -> Callable[int32, int32]:
            return increment

        fn anonymous() -> Callable[int32, int32]:
            return lambda value: int32 -> int32 => value + 1
        """
    )

    result = SemanticAnalyzer(Parser(Lexer("returning_hof.sl", source.splitlines()).tokenize()).parse()).analyze()
    assert result["diagnostics"] == []


def test_lambda_preserves_explicit_static_array_return_annotation() -> None:
    source = dedent(
        """
        fn make() -> Callable[int32, array[int8, 2]]:
            return lambda value: int32 -> array[int8, 2] => ![1, 2]
        """
    )

    result = SemanticAnalyzer(Parser(Lexer("array_lambda.sl", source.splitlines()).tokenize()).parse()).analyze()
    assert result["diagnostics"] == []


def test_lambda_capturing_self_is_rejected() -> None:
    source = dedent(
        """
        class Box:
            value: int32 = 1

            fn operation() -> Callable[int32]:
                return lambda => self.value
        """
    )

    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(Parser(Lexer("self_capture.sl", source.splitlines()).tokenize()).parse()).analyze()

    assert any("self" in str(item).lower() and "lambda" in str(item).lower() for item in error.value.exceptions)
