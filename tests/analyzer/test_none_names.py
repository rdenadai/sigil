"""A name needs a type, which None alone does not give."""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    ast = Parser(Lexer("none-names.sl", dedent(source).splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


# Coverage: docs/examples/02-intermediate/18-destructuring.sl
@pytest.mark.parametrize(
    "statement",
    [
        "let (x, y) = (None, 1)",
        "let (a, (x, c)) = (1, (None, 2))",
        "match (None, 1):\n        (x, 1) => print(2)\n        _ => print(1)",
        "match None:\n        x if 1 == 2 => print(2)\n        _ => print(1)",
    ],
)
def test_name_of_none_is_rejected(statement: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"fn main() -> None:\n    {statement}\n")

    failure = error.value.exceptions[0]
    assert isinstance(failure, SemanticError)
    assert failure.code == "E0300"
    assert "Cannot infer the type of 'x' from None" in str(failure)


@pytest.mark.parametrize(
    "statement",
    [
        "let (_, y) = (None, 1)",
        "match (None, 1):\n        (None, b) => print(b)\n        _ => print(1)",
        "let (x, y) = (nothing(), 1)",
    ],
)
def test_none_with_a_type_or_without_a_name_is_accepted(statement: str) -> None:
    analyze(f"fn nothing() -> None:\n    print(1)\nfn main() -> None:\n    {statement}\n")
