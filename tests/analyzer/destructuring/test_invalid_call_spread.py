"""Invalid call spreads; coverage program: docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from src.analyzer import SemanticAnalyzer

PAIR = """fn pair(a: int32, b: int32) -> tuple[int32, int32]:
    return (a, b)
"""


def _messages(parse, expression: str) -> list[str]:
    ast = parse(f"{PAIR}fn main() -> None:\n    let values = [1, 2]\n    let result = {expression}\n")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    return [item.message for item in error.value.exceptions]


@pytest.mark.parametrize("depth", [1, 2, 6])
def test_nested_spread_reports_its_cause_once(parse, depth) -> None:
    expression = "missing"
    for _ in range(depth):
        expression = f"pair(...{expression})"
    assert _messages(parse, expression) == ["Undefined variable 'missing'"]


@pytest.mark.parametrize("call", ["pair(...values)", "pair(1, ...values)", "min(...values)", "Ok(...values)"])
def test_spread_of_unknown_length_reports_no_argument_count(parse, call) -> None:
    assert _messages(parse, call) == ["Call spread requires a fixed tuple"]
