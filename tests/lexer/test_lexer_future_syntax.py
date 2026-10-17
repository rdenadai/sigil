"""Lexer contracts for syntax reserved for future language features."""

from collections.abc import Callable
from typing import Any

import pytest

from src.lexer import TokenLiteral


def test_custom_numeric_suffix_is_one_literal(lex: Callable[[str], list[Any]]) -> None:
    tokens = lex("let distance = 10m")
    literal_tokens = [token for token in tokens if token.value == "10m"]
    assert len(literal_tokens) == 1
    assert literal_tokens[0].type.name == "CUSTOM_NUMERIC"


@pytest.mark.parametrize(
    "source",
    [
        "10m",
        "1.5m",
        "0xffm",
        "1e2m",
        "1_000m",
        "10mètre",
        "10im",
        "1e",
        "1e+5e",
        "1abc",
    ],
)
def test_custom_numeric_suffix_keeps_numeric_body_and_suffix_together(
    lex: Callable[[str], list[Any]], source: str
) -> None:
    tokens = lex(f"let value = {source}")

    literal = next(token for token in tokens if token.value == source)

    assert literal.type.name == "CUSTOM_NUMERIC"


@pytest.mark.parametrize("source", ["10i", "1.5i"])
def test_exact_i_suffix_remains_complex(lex: Callable[[str], list[Any]], source: str) -> None:
    tokens = lex(f"let value = {source}")

    literal = next(token for token in tokens if token.value == source)

    assert literal.type == TokenLiteral.COMPLEX
