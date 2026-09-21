"""Lexer contracts for syntax reserved for future language features."""

from collections.abc import Callable
from typing import Any

import pytest

from src.lexer import TokenLiteral


@pytest.mark.xfail(strict=True, reason="docs/lang/03-advanced/020-custom-numeric-literals.md")
def test_custom_numeric_suffix_is_one_literal(lex: Callable[[str], list[Any]]) -> None:
    tokens = lex("let distance = 10m")
    literal_tokens = [token for token in tokens if token.value == "10m"]
    assert len(literal_tokens) == 1
    assert literal_tokens[0].type == TokenLiteral.INTEGER
