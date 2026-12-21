"""Diagnostics for reserved keywords in expressions and bindings."""

import pytest

from src.lexer import Lexer
from src.parser import Parser


@pytest.mark.parametrize("word", ["var", "struct", "enum", "with", "defer", "region"])
@pytest.mark.parametrize("statement", ["{word}", "let {word} = 1"])
def test_reserved_keyword_is_explained(word, statement):
    source = "fn main() -> None:\n    " + statement.format(word=word) + "\n"
    with pytest.raises(ExceptionGroup) as caught:
        Parser(Lexer(filename="test.sl", lines=source.splitlines()).tokenize()).parse()
    errors = caught.value.exceptions
    assert any(f"Keyword '{word}' is reserved" in str(error) for error in errors)
    if word == "var":
        assert any("'let'" in str(error) and "':='" in str(error) for error in errors)
