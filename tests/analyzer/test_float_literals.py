"""Analyzer coverage for docs/examples/01-basics/03-primitive-types.sl: the type and range of float literals."""

import pytest

from conftest import find_all
from src.analyzer import SemanticAnalyzer
from src.analyzer.types import FLOAT32, FLOAT64, INT64
from src.parser import ASTType


def _analyze(parse, body: str):
    return SemanticAnalyzer(parse(f"fn main() -> None:\n    {body}\n")).analyze()


def _errors(parse, body: str) -> list[str]:
    with pytest.raises(ExceptionGroup) as error:
        _analyze(parse, body)
    return [item.message for item in error.value.exceptions]


@pytest.mark.parametrize(
    "body",
    [
        "let x: float64 = 1.7976931348623157e308",
        "let x: float64 = -1.7976931348623157e308",
        "let x: float32 = 3.4028234663852886e38",
        # Rounds down to the largest float32.
        "let x: float32 = 3.4028235e38",
    ],
)
def test_the_largest_finite_value_is_accepted(parse, body):
    _analyze(parse, body)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("let x: float64 = 1.8e308", "Value 1.8e308 out of range for float64"),
        ("let x: float32 = 3.4028236e38", "Value 3.4028236e38 out of range for float32"),
    ],
)
def test_a_value_that_rounds_to_infinity_is_out_of_range(parse, body, message):
    assert _errors(parse, f"{body}\n    print(x)") == [message]


DECLARATIONS = """fn same(value: float64, other: complex = 1.5) -> float64:
    return value

fn quotient(value: float64 = 1 / 3) -> float64:
    return -1.5 / 2.5

record Pair:
    left: complex
    right: Union[float64, string] = 1.5

"""


@pytest.mark.parametrize(
    "body",
    [
        "print(float64(1.5))",
        "print(float64(-(1.5)))",
        "print(float64(-1.5 / 3))",
        "print(float64(true ? 1.5 : 2.5))",
        "print(complex(1.5, -1.0 / 3.0))",
        "print(complex(imag=1.5))",
        "let x: complex = 1.5",
        "print(1.5 + 2i)",
        "print(2i == 1.5 / 2.5)",
        "print(same(1.5, 1.0 / 3.0))",
        "let x: Union[float64, string] = 1.5 / 2.5",
        "let x: Union[float64, string] = 'a'\n    print(1.5 == x)",
        "let x: float64 = 1\n    print(true ? x : 1.5 / 2.5)",
        "let x: float64 = 1\n    print(true ? x : false ? 1.5 : 2.5)",
        "let x: float64 = 1\n    print([x, 1.5 / 2.5])",
        "let x: float64 = 1\n    let y = match 1:\n        1 => x\n        _ => 1.5",
        "let x: float64 = 1\n    let y: float64 = 2\n    (x, y) := (1.5, 2.5 / 1.5)",
        "let x: float64 = match 1:\n        1 => 1.5 / 2.5\n        _ => 1.5",
        "let x: float64 = 1\n    print(1.5 |> _ * x)",
        "let x: list[float64] = [1]\n    print(1.5 in x)",
        "let x: map[float64, int32] = {1: 1}\n    print(-1.5 not in x)",
        "let x: Callable[float64] = lambda -> float64 => 1.5 / 2.5",
    ],
)
def test_a_literal_takes_the_float64_its_use_expects(parse, body):
    ast = parse(f"{DECLARATIONS}fn main() -> None:\n    {body}\n")
    node_types = SemanticAnalyzer(ast).analyze()["node_types"]
    literals = [node for node in find_all(ast, ASTType.FLOAT_LITERAL) if id(node) in node_types]
    assert literals
    assert {node_types[id(node)] for node in literals} == {FLOAT64}


@pytest.mark.parametrize(
    "body",
    [
        "let x = 1.5",
        "print(1.5)",
        "print(string(1.5))",
        "print(float32(1.5))",
        "print(int64(1.5))",
        "let x: Union[float32, float64] = 1.5",
        "let x: float32 = 1\n    print(x * 1.5)",
    ],
)
def test_a_literal_is_float32_where_no_float64_is_expected(parse, body):
    ast = parse(f"fn main() -> None:\n    {body}\n")
    node_types = SemanticAnalyzer(ast).analyze()["node_types"]
    assert {node_types[id(node)] for node in find_all(ast, ASTType.FLOAT_LITERAL)} == {FLOAT32}


def test_an_integer_literal_keeps_its_union_member(parse):
    ast = parse("fn main() -> None:\n    let x: Union[float64, int64] = 3000000000 * 1\n")
    node_types = SemanticAnalyzer(ast).analyze()["node_types"]
    assert {node_types[id(node)] for node in find_all(ast, ASTType.INTEGER_LITERAL)} == {INT64}


@pytest.mark.parametrize("comparison", ["0.5 < 1.5 < x", "x > 2.5 > 1.5", "0.5 < 1.5 < x < 2.5 < 3.5", "1 < 2 < x"])
def test_literals_side_by_side_take_the_type_of_the_chain(parse, comparison):
    ast = parse(f"fn main() -> None:\n    let x: float64 = 1.5\n    print({comparison})\n")
    node_types = SemanticAnalyzer(ast).analyze()["node_types"]
    [chain] = find_all(ast, ASTType.CHAINED_COMPARISON_EXPRESSION)
    assert {node_types[id(operand)] for operand in chain.children} == {FLOAT64}


def test_integers_in_a_chain_of_literals_take_the_type_of_a_float(parse):
    ast = parse("fn main() -> None:\n    print(-3 < 1 < 2.5)\n")
    node_types = SemanticAnalyzer(ast).analyze()["node_types"]
    [chain] = find_all(ast, ASTType.CHAINED_COMPARISON_EXPRESSION)
    assert {node_types[id(operand)] for operand in chain.children} == {FLOAT32}


def test_a_literal_does_not_take_two_types_in_a_chain(parse):
    body = "let x: float64 = 1.5\n    let y: int32 = 1\n    print(x < 7 < y)"
    assert _errors(parse, body) == ["Cannot compare float64 with int32"]
