"""`r'...'` and `r"..."`, texts in which `\\` is a plain character.

Coverage program: docs/examples/02-intermediate/30-regular-expressions.sl.
"""

import pytest

from src.lexer import Lexer, TokenIdentifier, TokenLiteral
from src.lexer.scanners import decode_string_value


@pytest.mark.parametrize(
    ("literal", "text"),
    [
        (r"r'\d+\\'", r"\d+\\"),
        (r"r'\'", "\\"),
        ("r''", ""),
        ('r""', ""),
        ("""r"it's \\s" """, "it's \\s"),
        ("""r'a "b" # c'""", 'a "b" # c'),
        (r"r'\u{41}\n'", r"\u{41}\n"),
    ],
)
def test_a_raw_string_keeps_its_characters(literal: str, text: str) -> None:
    token = Lexer("raw.sl", [literal]).tokenize()[0]
    assert token.type is TokenLiteral.STRING
    assert decode_string_value(token.value) == text
    assert (token.column, token.end_column) == (1, len(literal.rstrip()) + 1)


def test_the_name_r_stays_a_name() -> None:
    tokens = Lexer("raw.sl", ["r = r + 'a'"]).tokenize()
    assert [token.type for token in tokens[:3:2]] == [TokenIdentifier.IDENTIFIER] * 2


@pytest.mark.parametrize("literal", ["r'abc", 'r"abc', "r\"it's"])
def test_a_raw_string_needs_its_end(literal: str) -> None:
    with pytest.raises(ExceptionGroup) as caught:
        Lexer("raw.sl", [literal]).tokenize()
    assert "Unterminated string literal" in str(caught.value.exceptions[0])
