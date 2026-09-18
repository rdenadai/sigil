from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import GenericType, INT32
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    tokens = Lexer("records.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def rejects(source: str, text: str) -> None:
    with pytest.raises(Exception) as error:
        analyze(source)
    assert text in str(error.value)


def test_record_fields_and_defaults_are_registered() -> None:
    result = analyze("""
        record Pair[T]:
            first: T
            second: int32 = 0
    """)

    pair = result["symbols"]["Pair"]
    assert pair.type_parameters == ("T",)
    assert str(pair.fields["first"].type) == "T"
    assert str(pair.fields["second"].type) == "int32"
    assert pair.fields["second"].value == "0"
    assert pair.fields["first"].is_mutable is False


def test_named_record_literal_checks_fields_and_specializes_type() -> None:
    result = analyze("""
        record Pair[T]:
            first: T
            second: T

        fn main() -> None:
            let pair = Pair[int32] { first: 1, second: 2 }
    """)

    literal = result["body"][1].children[0].children[0]
    assert result["node_types"][id(literal)] == GenericType(result["symbols"]["Pair"].type, (INT32,))


def test_record_literal_infers_generic_arguments_from_fields() -> None:
    result = analyze("""
        record Pair[T]:
            first: T
            second: T

        fn main() -> None:
            let pair = Pair { first: 1, second: 2 }
    """)

    literal = result["body"][1].children[0].children[0]
    assert literal.metadata["resolved_type_arguments"] == (INT32,)


def test_record_literal_uses_default_fields() -> None:
    analyze("""
        record Point:
            x: int32
            y: int32 = 0

        fn main() -> None:
            let point = Point { x: 1 }
    """)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("record Point:\n    x: int32\n\nfn main() -> None:\n    let point = Point { }", "Missing required field 'x'"),
        (
            "record Point:\n    x: int32\n\nfn main() -> None:\n    let point = Point { x: 1, z: 2 }",
            "Unknown field 'z'",
        ),
        (
            "record Point:\n    x: int32\n\nfn main() -> None:\n    let point = Point { x: 1, x: 2 }",
            "Duplicate field 'x'",
        ),
        (
            "record Pair[T]:\n    first: T\n\nfn main() -> None:\n    let pair = Pair[int32, int32] { first: 1 }",
            "Record 'Pair' expects 1 type argument(s), got 2",
        ),
    ],
)
def test_record_literal_rejects_invalid_fields_and_arity(source: str, message: str) -> None:
    rejects(source, message)


def test_record_fields_are_immutable() -> None:
    rejects(
        """
        record Point:
            x: int32

        fn main() -> None:
            let point = Point { x: 1 }
            point.x = 2
    """,
        "Cannot assign to immutable record field 'x'",
    )


def test_generic_record_default_cannot_depend_on_type_parameter() -> None:
    rejects(
        """
        record Box[T]:
            value: T = 0
        """,
        "Generic record field default",
    )


def test_record_literal_checks_explicit_type_parameter_bounds() -> None:
    rejects(
        """
        protocol Sized:
            fn size(self) -> int32

        record Box[T: Sized]:
            value: T

        fn main() -> None:
            let box = Box[int32] { value: 1 }
        """,
        "does not conform to protocol 'Sized'",
    )


def test_record_literal_checks_inferred_type_parameter_bounds() -> None:
    rejects(
        """
        protocol Sized:
            fn size(self) -> int32

        record Box[T: Sized]:
            value: T

        fn main() -> None:
            let box = Box { value: 1 }
        """,
        "does not conform to protocol 'Sized'",
    )
