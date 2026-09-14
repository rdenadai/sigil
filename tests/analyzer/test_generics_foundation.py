from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    tokens = Lexer("generics-foundation.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def rejects(source: str, text: str) -> None:
    with pytest.raises(Exception) as error:
        analyze(source)
    assert text in str(error.value)


def test_generic_function_binds_type_parameters_in_signature_and_body() -> None:
    result = analyze("""
        fn identity[T](value: T) -> T:
            return value
    """)

    function = result["symbols"]["identity"]
    assert function.type_parameters == ("T",)
    assert str(function.type.parameters[0]) == "T"
    assert function.type.returns == function.type.parameters[0]


def test_generic_class_binds_type_parameters_in_attributes() -> None:
    result = analyze("""
        class Box[T]:
            value: T
    """)

    class_symbol = result["symbols"]["Box"]
    assert class_symbol.type_parameters == ("T",)
    assert str(class_symbol.attributes["value"].type) == "T"


def test_user_defined_generic_annotation_resolves_arguments() -> None:
    result = analyze("""
        class Box[T]:
            value: T

        fn use(box: Box[int32]) -> None:
            return
    """)

    parameter_type = result["symbols"]["use"].type.parameters[0]
    assert str(parameter_type) == "Box[int32]"
    assert parameter_type.arguments[0].name == "int32"


def test_unknown_generic_name_is_rejected() -> None:
    rejects("let value: Missing[int32] = None", "Unknown generic type 'Missing'")


def test_duplicate_generic_parameters_are_rejected() -> None:
    rejects("fn identity[T, T](value: T) -> T:\n    return value", "Duplicate type parameter 'T'")


def test_generic_application_arity_is_validated() -> None:
    rejects(
        "class Box[T]:\n    value: T\n\nfn use(box: Box[int32, string]) -> None:\n    return",
        "Generic type 'Box' expects 1 argument(s), got 2",
    )


def test_type_parameters_must_be_bound() -> None:
    rejects("fn bad(value: T) -> None:\n    return", "Unknown type 'T'")
