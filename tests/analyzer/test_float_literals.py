"""Analyzer coverage for docs/examples/01-basics/03-primitive-types.sl: the type and range of float literals."""

import pytest

from src.analyzer import SemanticAnalyzer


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
