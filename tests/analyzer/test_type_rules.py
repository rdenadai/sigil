from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    tokens = Lexer("type-rules.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def rejects(source: str, text: str = "TypeMismatchError") -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any(text in str(item) for item in error.value.exceptions)


def test_ordered_comparison_requires_compatible_numeric_operands() -> None:
    rejects("let value = 1 < 'text'", "Cannot compare")


def test_bitwise_and_shift_require_integer_operands() -> None:
    rejects("let value = 1.0 << 2.0", "requires integer")
    rejects("let value = 1i & 2i", "requires integer")


def test_complex_rejects_ordering_and_floor_division() -> None:
    rejects("let value = 1i < 2i", "Cannot compare")
    rejects("let value = 1i // 2i", "does not support")


def test_integer_division_returns_float() -> None:
    result = analyze("let value = 1 / 2")

    assert str(result["node_types"][id(result["body"][0].children[0])]) == "float32"


def test_explicit_numeric_cast_is_preserved() -> None:
    result = analyze("let value: float32 = float32(1)")
    expression = result["body"][0].children[0]

    assert expression.type.value == "CastExpression"


def test_unknown_generic_type_is_rejected() -> None:
    rejects("let values: list[Missing] = []", "Unknown type")


def test_empty_inferred_collection_is_rejected_before_codegen() -> None:
    rejects("let values = []", "Unknown")


def test_compound_assignment_validates_operator_domain() -> None:
    rejects(
        """
        fn main() -> None:
            let value: bool = true
            value += false
        """,
        "Cannot perform",
    )


def test_postfix_increment_requires_mutable_numeric_lvalue() -> None:
    rejects("let value = 1++", "assignable")


def test_result_constructor_requires_one_argument() -> None:
    rejects("let value = Ok()", "expects")
