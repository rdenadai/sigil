"""Invalid literals in annotations must produce parser diagnostics."""

import pytest

from src.lexer import Lexer
from src.parser import Parser
from src.parser.schema import ParserError


@pytest.mark.parametrize(
    "source",
    [
        "let x: 'abc' = 'abc'\n",
        "fn f(x: 'abc') -> None:\n    pass\n",
        "record R:\n    x: 'abc'\n",
        "fn f() -> 'abc':\n    pass\n",
    ],
)
def test_string_literal_is_not_a_type(source: str) -> None:
    tokens = Lexer(filename="test.sl", lines=source.splitlines()).tokenize()
    with pytest.raises(ExceptionGroup) as errors:
        Parser(tokens).parse()
    assert any(isinstance(error, ParserError) for error in errors.value.exceptions)
    assert "Expected type annotation" in str(errors.value.exceptions[0])


@pytest.mark.parametrize(
    "source",
    [
        "let x: ... = 1\n",
        "fn f(x: ...) -> None:\n    pass\n",
        "fn f(x: ...\n",
        "fn f() -> ...:\n    pass\n",
        "let f = lambda x: ... => 1\n",
        "record R:\n    x: ...\n",
        "enum E:\n    A { x: ... }\n",
    ],
)
def test_ellipsis_is_not_a_type(source: str) -> None:
    tokens = Lexer(filename="test.sl", lines=source.splitlines()).tokenize()
    with pytest.raises(ExceptionGroup) as errors:
        Parser(tokens).parse()
    assert "Expected type annotation" in str(errors.value.exceptions[0])
