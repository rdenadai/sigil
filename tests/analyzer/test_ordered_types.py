"""Types with `<` and `min`: docs/examples/01-basics/05c-string-order.sl."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.lexer import Lexer
from src.parser import Parser


def _errors(expression: str) -> list[tuple[str | None, str]]:
    lines = f"fn main() -> None:\n    let x = {expression}\n".splitlines()
    try:
        SemanticAnalyzer(Parser(Lexer("order.sl", lines).tokenize(), lines).parse()).analyze()
    except ExceptionGroup as group:
        return [(error.code, error.message) for error in group.exceptions]  # type: ignore[attr-defined]
    except SemanticError as error:
        return [(error.code, error.message)]
    return []


@pytest.mark.parametrize("left, right", [("'a'", "'b'"), ("c'a'", "c'b'"), ("1", "2"), ("b'a'", "b'b'")])
def test_ordered_types(left: str, right: str) -> None:
    for operator in ("<", "<=", ">", ">="):
        assert _errors(f"{left} {operator} {right}") == []
    assert _errors(f"{left} < {right} <= {left}") == []
    assert _errors(f"min({left}, max({left}, {right}))") == []


@pytest.mark.parametrize(
    ("expression", "error"),
    [
        ("'a' < c'b'", ("E0300", "Cannot compare string with char")),
        ("'a' < 1", ("E0300", "Cannot compare string with int32")),
        ("true < false", ("E0300", "Cannot compare bool with bool")),
        ("('a', 1) < ('b', 1)", ("E0300", "Cannot compare tuple[string, int32] with tuple[string, int32]")),
        ("'a' < 'b' < c'c'", ("E0300", "Cannot compare string with char")),
        ("min('a', c'b')", ("E0307", "min expects arguments with the same type")),
        ("max(true, false)", ("E0307", "max expects numbers, characters, or strings, got bool")),
        ("'a' + 'b'", ("E0300", "Cannot perform operation '+' between string and string")),
    ],
)
def test_types_without_an_order(expression: str, error: tuple[str, str]) -> None:
    assert _errors(expression) == [error]
