"""Analyzer coverage for docs/examples/01-basics/04-operators.sl: literal operands take the other type."""

import pytest

from conftest import find_first
from src.analyzer import SemanticAnalyzer
from src.analyzer.types import FLOAT64, INT64
from src.parser import ASTType


def _errors(parse, body: str) -> list[str]:
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(parse(f"fn main() -> None:\n{body}\n")).analyze()
    return [str(item) for item in error.value.exceptions]


@pytest.mark.parametrize(
    ("declaration", "expression", "expected"),
    [
        ("let value: int64 = 7", "value + 2", INT64),
        ("let value: int64 = 7", "2 * value", INT64),
        ("let value: float64 = 7.5", "value - 2", FLOAT64),
        ("let value: float64 = 7.5", "value * -0.5", FLOAT64),
    ],
)
def test_literal_operand_takes_the_other_operand_type(parse, declaration, expression, expected):
    ast = parse(f"fn main() -> None:\n    {declaration}\n    let result = {expression}\n")
    node_types = SemanticAnalyzer(ast).analyze()["node_types"]
    binary = find_first(ast, ASTType.BINARY_EXPRESSION)
    assert node_types[id(binary)] == expected
    assert all(node_types[id(child)] == expected for child in binary.children)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("    let value: int8 = 7\n    let result = value + 300", "Value 300 out of range for int8"),
        ("    let value: int8 = 7\n    value += 128", "Value 128 out of range for int8"),
        ("    let value: int32 = 7\n    let result = value + 2.5", "between int32 and float32"),
        ("    let value: int32 = 7\n    value **= 0.5", "between int32 and float32"),
        ("    let value: byte = b'a'\n    let result = value == 97", "Cannot compare byte with int32"),
    ],
)
def test_literal_operand_keeps_the_declaration_rules(parse, body, message):
    assert any(message in error for error in _errors(parse, body))
