"""How deeply a program may nest."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def _analyze(expression: str) -> None:
    lines = ["fn main() -> None:", "    let a = 1", f"    let b = {expression}"]
    SemanticAnalyzer(Parser(Lexer("deep.sl", lines).tokenize(), lines).parse()).analyze()


def _nested(kind: str, levels: int) -> str:
    return {
        "sum": " + ".join(["a"] * levels),
        "parentheses": "(" * levels + "a" + ")" * levels,
        "sign": "- " * levels + "a",
        "ternary": "a == 1 ? 1 : " * levels + "2",
    }[kind]


@pytest.mark.parametrize("kind", ["sum", "parentheses", "sign", "ternary"])
def test_hundreds_of_levels_are_accepted(kind: str) -> None:
    _analyze(_nested(kind, 500))


@pytest.mark.parametrize("kind", ["sum", "parentheses", "sign", "ternary"])
def test_code_that_nests_too_deeply_is_an_error_with_a_place(kind: str) -> None:
    with pytest.raises(ExceptionGroup) as raised:
        _analyze(_nested(kind, 6000))
    (error,) = raised.value.exceptions
    assert error.message == "Source nests too deeply"
    assert error.line == 3
    assert error.column > 13
