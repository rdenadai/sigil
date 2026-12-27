"""Analyzer coverage for docs/examples/01-basics/04-operators.sl: literal operands take the other type."""

import pytest

from conftest import find_all, find_first
from src.analyzer import SemanticAnalyzer
from src.analyzer.types import FLOAT32, FLOAT64, INT32, INT64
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
        ("let value: float64 = 7.5", "(true ? 1.0 : -1.0) / value", FLOAT64),
        ("let value: float64 = 7.5", "value * (false ? (1) : (true ? -2.0 : 1e80))", FLOAT64),
        ("let value: int64 = 7", "value + ((false ? 1 : -2))", INT64),
        ("let value: int64 = 7", "value + match true:\n        true => 2\n        _ => -1", INT64),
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
        ("    let value: int8 = 7\n    value += (true ? 1 : 128)", "Value 128 out of range for int8"),
        (
            "    let value: int8 = 7\n    let x = value + match true:\n        _ => -129",
            "Value -129 out of range for int8",
        ),
        ("    let value: int64 = 7\n    let x = value + (true ? 1 : 2.5)", "between int64 and float32"),
        ("    let value: float64 = 7.5\n    let x = (true ? 1.0 : float32(2)) / value", "between float32 and float64"),
        ("    let value: int32 = 7\n    let result = value + 2.5", "between int32 and float32"),
        ("    let value: int32 = 7\n    value **= 0.5", "between int32 and float32"),
        ("    let value: byte = b'a'\n    let result = value == 97", "Cannot compare byte with int32"),
    ],
)
def test_literal_operand_keeps_the_declaration_rules(parse, body, message):
    assert any(message in error for error in _errors(parse, body))


@pytest.mark.parametrize(
    ("declaration", "expected"),
    [
        ("let x: float64 = -0.1", FLOAT64),
        ("let x: float64 = 1.5 * 2.0", FLOAT64),
        ("let x: float64 = (0.1 + 0.2) / -3.0", FLOAT64),
        ("let x: Option[float64] = -0.1", FLOAT64),
        ("let x: float32 = -0.1", FLOAT32),
        ("let x = -0.1", FLOAT32),
    ],
)
def test_float_literals_take_the_declared_float_type(parse, declaration, expected):
    ast = parse(f"fn main() -> None:\n    {declaration}\n")
    node_types = SemanticAnalyzer(ast).analyze()["node_types"]
    literals = find_all(ast, ASTType.FLOAT_LITERAL)
    assert literals
    assert all(node_types[id(literal)] == expected for literal in literals)


@pytest.mark.parametrize(
    "statement",
    [
        "let x: float64 = a * (1.0 / 3.0)",
        "let x: float64 = 2.0 * 3.0 * a",
        "let x: float64 = (a + 0.1) * (0.2 - 0.1)",
        "let x: float64 = 0.0\n    x := a * (2.0 + 1.0)",
        "print(scale(a))",
        "print(pick[float32](a * (1.0 - 0.5)))",
    ],
)
def test_mixed_float_arithmetic_keeps_the_operand_type(parse, statement):
    source = (
        "fn scale(a: float32) -> float64:\n    return a * (1.0 - 0.5)\n"
        "fn pick[T](v: T) -> T:\n    return v\n"
        f"fn main() -> None:\n    let a: float32 = 1.5\n    {statement}\n"
    )
    SemanticAnalyzer(parse(source)).analyze()


def test_only_results_take_the_operand_type(parse):
    ast = parse("""fn main():
    let scale: float64 = 7.5
    let n: int32 = 2
    let result = scale * match n:
        1 if n > 0 => 0.1
        _ => n == 2 ? -1.25 : 2.5
""")
    types = SemanticAnalyzer(ast).analyze()["node_types"]
    for kind in (ASTType.MATCH_EXPRESSION, ASTType.TERNARY_EXPRESSION, ASTType.UNARY_EXPRESSION, ASTType.FLOAT_LITERAL):
        nodes = find_all(ast, kind)
        assert nodes and all(types[id(node)] == FLOAT64 for node in nodes)
    assert all(types[id(node)] == INT32 for node in find_all(ast, ASTType.INTEGER_LITERAL))
