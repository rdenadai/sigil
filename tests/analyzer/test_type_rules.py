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


def test_byte_arithmetic_promotes_to_int32() -> None:
    result = analyze("let value = b'A' + 1")
    expression = result["body"][0].children[0]

    assert str(result["node_types"][id(expression)]) == "int32"


@pytest.mark.parametrize("source", ["b'A' + b'B'", "b'A' + int8(1)", "b'A' // b'B'", "b'A' % b'B'"])
def test_byte_integer_operations_promote_to_int32(source: str) -> None:
    result = analyze(f"let value = {source}")
    expression = result["body"][0].children[0]

    assert str(result["node_types"][id(expression)]) == "int32"


def test_byte_ordering_is_supported() -> None:
    result = analyze("let value = b'\\xff' > b'\\x01'")
    expression = result["body"][0].children[0]

    assert str(result["node_types"][id(expression)]) == "bool"


def test_complex_component_cannot_be_complex() -> None:
    rejects("let value = complex(1i)", "complex as a complex component")


@pytest.mark.parametrize("source", ["'x'", "true", "None", "[1]"])
def test_complex_rejects_non_numeric_components(source: str) -> None:
    rejects(f"let value = complex({source})", "Cannot cast")


@pytest.mark.parametrize("source", ["b'A'", "int8(1)", "int32(1)", "int64(1)", "float32(1.0)", "float64(1.0)"])
def test_complex_accepts_all_numeric_component_types(source: str) -> None:
    result = analyze(f"let value = complex({source}, {source})")
    expression = result["body"][0].children[0]

    assert str(result["node_types"][id(expression)]) == "complex"


@pytest.mark.parametrize("source", ["b'A' & b'B'", "b'A' | b'B'", "b'A' ^ b'B'", "b'A' << 1", "b'A' >> 1"])
def test_byte_bitwise_and_shift_operations_promote_to_int32(source: str) -> None:
    result = analyze(f"let value = {source}")
    expression = result["body"][0].children[0]

    assert str(result["node_types"][id(expression)]) == "int32"


def test_byte_power_promotes_to_int32() -> None:
    result = analyze("let value = b'A' ** 2")
    expression = result["body"][0].children[0]

    assert str(result["node_types"][id(expression)]) == "int32"


def test_complex_power_without_lowering_is_rejected() -> None:
    rejects("let value = complex(1) ** complex(2)", "Cannot perform operation")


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
