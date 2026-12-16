"""Receiver aliases read by class patterns before a constructor initializes its fields."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


PATTERN = "let Box { value: before } = receiver"


def analyze_constructor(*statements: str) -> None:
    body = "\n".join(f"        {line}" for statement in statements for line in statement.split("\n"))
    source = f"""class Box:
    pub value: int32
    fn new(value: int32, other: Box, third: Box):
{body}
        self.value = value

fn choose(box: Box) -> Box:
    return box
"""
    SemanticAnalyzer(Parser(Lexer("program.sl", source.splitlines()).tokenize()).parse()).analyze()


@pytest.mark.parametrize(
    "statements",
    [
        pytest.param(("let receiver = self", "receiver := choose(other)", PATTERN), id="call"),
        pytest.param(("let receiver = self", "receiver := (value > 0 ? other : third)", PATTERN), id="ternary"),
        pytest.param(
            ("let receiver = self", "receiver := other", "if value > 0:\n    print(value)", PATTERN),
            id="statement-between",
        ),
        pytest.param(("let (receiver, rest) = (other, self)", PATTERN), id="tuple"),
        pytest.param(
            ("let receiver = self", "let rest = other", "(receiver, rest) := (rest, receiver)", PATTERN), id="swap"
        ),
        pytest.param(
            ("let receiver = other", f"if value > 0:\n    receiver := self\nelse:\n    {PATTERN}"), id="other-branch"
        ),
        pytest.param(("let receiver = self", f"if value > 0:\n    let receiver = other\n    {PATTERN}"), id="shadow"),
    ],
)
def test_pattern_accepts_binding_that_no_longer_holds_the_receiver(statements: tuple[str, ...]) -> None:
    analyze_constructor(*statements)


@pytest.mark.parametrize(
    "statements",
    [
        pytest.param(("let alias = self", "let receiver = alias", PATTERN), id="chain"),
        pytest.param(("let receiver = (value > 0 ? other : self)", PATTERN), id="ternary"),
        pytest.param(("let (receiver, rest) = (self, other)", PATTERN), id="tuple"),
        pytest.param(
            ("let receiver = other", "let rest = self", "(receiver, rest) := (rest, receiver)", PATTERN), id="swap"
        ),
        pytest.param(("let receiver = other", "if value > 0:\n    receiver := self", PATTERN), id="branch"),
        pytest.param(("let receiver = self", "if value > 0:\n    receiver := other", PATTERN), id="kept-by-branch"),
        pytest.param(
            ("let receiver = other", f"loop value > 0:\n    {PATTERN}\n    receiver := self"), id="previous-iteration"
        ),
        pytest.param(
            (
                "let receiver = other",
                "let middle = other",
                f"for item in 0..3:\n    {PATTERN}\n    receiver := middle\n    middle := self",
            ),
            id="earlier-iteration-chain",
        ),
    ],
)
def test_pattern_rejects_binding_that_may_hold_the_receiver(statements: tuple[str, ...]) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze_constructor(*statements)
    assert any("read before constructor initialization" in str(item) for item in error.value.exceptions)
