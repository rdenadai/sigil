from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.analyzer.types import INT32, FunctionType
from src.lexer import Lexer
from src.parser import Parser


def test_function_typed_variable_can_be_called() -> None:
    source = dedent(
        """
        fn add(left: int32, right: int32) -> int32:
            return left + right

        fn main() -> None:
            let operation = add
            let value: int32 = operation(1, 2)
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("callable.sl", source.splitlines()).tokenize()).parse()).analyze()

    assert analysis["body"]


def test_calling_non_callable_variable_reports_semantic_error(parse) -> None:
    ast = parse("let number = 7\nnumber()")

    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()

    assert any("'number' is not callable" in str(item) for item in error.value.exceptions)


def test_bare_callable_annotation_is_rejected() -> None:
    source = dedent(
        """
        fn add(left: int32, right: int32) -> int32:
            return left + right

        fn main() -> None:
            let operation: Callable = add
        """
    )
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(Parser(Lexer("callable.sl", source.splitlines()).tokenize()).parse()).analyze()

    assert any("'Callable' needs type arguments" in str(item) for item in error.value.exceptions)


def test_bare_callable_parameter_cannot_be_invoked() -> None:
    source = dedent(
        """
        fn apply(operation: Callable) -> int32:
            return operation(1)
        """
    )

    with pytest.raises(SemanticError) as error:
        SemanticAnalyzer(Parser(Lexer("bare_callable.sl", source.splitlines()).tokenize()).parse()).analyze()

    assert "'Callable' needs type arguments" in str(error.value)


def test_bare_callable_parameter_is_rejected_before_argument_check() -> None:
    source = dedent(
        """
        fn apply(operation: Callable) -> None:
            return

        fn main() -> None:
            apply(1)
        """
    )

    with pytest.raises(SemanticError) as error:
        SemanticAnalyzer(Parser(Lexer("callable_argument.sl", source.splitlines()).tokenize()).parse()).analyze()

    assert "'Callable' needs type arguments" in str(error.value)


def test_explicitly_specialized_generic_function_can_be_a_value() -> None:
    source = dedent(
        """
        fn identity[T](value: T) -> T:
            return value

        fn main() -> None:
            let operation: Callable[int32, int32] = identity[int32]
            let value: int32 = operation(1)
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("generic_callable.sl", source.splitlines()).tokenize()).parse()).analyze()

    operation = next(scope.symbols["operation"] for scope in analysis["scopes"] if "operation" in scope.symbols)
    assert operation.type == FunctionType("callable", (INT32,), INT32)


def test_unspecialized_generic_function_cannot_be_a_value() -> None:
    source = dedent(
        """
        fn identity[T](value: T) -> T:
            return value

        fn main() -> None:
            let operation = identity
        """
    )

    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(Parser(Lexer("generic_callable.sl", source.splitlines()).tokenize()).parse()).analyze()

    assert any("specialization" in str(item).lower() for item in error.value.exceptions)


def test_inferred_function_value_preserves_named_arguments_and_defaults() -> None:
    source = dedent(
        """
        fn add(left: int32, right: int32 = 1) -> int32:
            return left + right

        fn main() -> None:
            let operation = add
            let value: int32 = operation(right=2, left=1)
        """
    )

    analysis = SemanticAnalyzer(Parser(Lexer("callable_names.sl", source.splitlines()).tokenize()).parse()).analyze()
    assert analysis["diagnostics"] == []


def test_nested_lambda_can_capture_callable_and_value_from_outer_scope() -> None:
    source = dedent(
        """
        fn make(operation: Callable[int32, int32], offset: int32) -> Callable[int32, Callable[int32, int32]]:
            return lambda value: int32 => (lambda item: int32 -> int32 => operation(item) + value + offset)
        """
    )

    analysis = SemanticAnalyzer(
        Parser(Lexer("nested_callable_capture.sl", source.splitlines()).tokenize()).parse()
    ).analyze()

    assert analysis["diagnostics"] == []


def test_calling_a_field_says_that_it_is_one(parse) -> None:
    source = "class A:\n    pub n: int32 = 1\n    pub f: Callable[int32, int32] = lambda n => n\n"
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(parse(f"{source}\nlet x = A().n()\nlet y = A().f(1)\n")).analyze()

    assert [item.help for item in error.value.exceptions] == [
        "'n' is a field, not a method",
        "'f' is a field, not a method. To call its function, name it first: `let f = ...`",
    ]


def test_calling_a_field_of_a_protocol_says_that_it_is_one(parse) -> None:
    protocol = "protocol H:\n    run: Callable[int32, int32]\n"
    source = f"{protocol}fn f(h: H) -> int32:\n    return h.run(1)\nfn g[T: H](h: T) -> int32:\n    return h.run(1)\n"
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(parse(source)).analyze()

    advice = "'run' is a field, not a method. To call its function, name it first: `let run = ...`"
    assert [item.help for item in error.value.exceptions] == [advice, advice]
