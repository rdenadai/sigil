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


@pytest.mark.parametrize("call", ["add(...{})", "counters.add(...{})", "nested.add(...{})"])
@pytest.mark.parametrize(
    ("source", "message"),
    [("(1)", "Call spread requires a fixed tuple"), ("missing", "Undefined variable 'missing'")],
)
def test_wrong_spread_into_a_junction_is_one_error(parse, call: str, source: str, message: str) -> None:
    # Coverage program: docs/examples/03-advanced/18-junctions.sl
    program = f"""class Counter:
    pub fn add(self, value: int32) -> int32:
        return value
fn one(value: int32) -> int32:
    return value
fn main() -> None:
    let add = any(one, one)
    let counters = any(Counter(), Counter())
    let nested = any(all(Counter(), Counter()))
    print({call.format(source)})
"""
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(parse(program)).analyze()
    assert [item.message for item in error.value.exceptions] == [message]
