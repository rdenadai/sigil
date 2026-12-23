"""A lambda body is one expression on the line of its `=>` (docs/examples/01-basics/07-functions.sl)."""

import pytest

from src.lexer import Lexer
from src.parser import Parser
from src.parser.schema import ParserError


def _errors(source: str) -> list[ParserError]:
    lines = source.splitlines()
    try:
        Parser(Lexer("lambda.sl", lines).tokenize(), lines).parse()
    except ExceptionGroup as group:
        return [error for error in group.exceptions if isinstance(error, ParserError)]
    return []


@pytest.mark.parametrize(
    ("source", "places"),
    [
        (
            "fn main() -> None:\n"
            "    let f = lambda x: int32 -> int32 =>\n"
            "        let y = x + 5\n"
            "        return y\n"
            "    print(f(1))\n",
            [(3, 9)],
        ),
        ("let f = lambda x: int32 =>\n    x + 1\nprint(f(1))\n", [(2, 5)]),
        ("let f = lambda =>\n\n    # comment\n    if a:\n        print(1)\n    print(2)\nprint(3)\n", [(4, 5)]),
        ("print(apply(lambda x: int32 =>\n    x + 1\n))\nprint(2)\n", [(2, 5)]),
        ("print(apply(lambda x: int32 =>\n    let y = (x)\n    y + 1), 3)\nprint(2)\n", [(2, 5)]),
        ("let fs = [\n    lambda x =>\n        g(x,\n            1),\n    lambda x => x,\n]\nprint(2)\n", [(3, 9)]),
        ("let fs = [\n    lambda x =>\n        x,\n    lambda x =>\n        x\n]\nprint(2)\n", [(3, 9), (5, 9)]),
        ("class A:\n    f: Callable[int32, int32] = lambda x =>\n        x\n    y: int32 = 1\n", [(3, 9)]),
        ("match a:\n    1 => apply(lambda x =>\n        x)\n    _ => print(1)\nprint(2)\n", [(3, 9)]),
        ("let f = λ x: int32 =>\n    return x\nprint(2)\n", [(2, 5)]),
    ],
)
def test_a_lambda_block_is_one_error_that_suggests_a_local_function(source: str, places: list[tuple[int, int]]) -> None:
    errors = _errors(source)

    assert [(error.line, error.column) for error in errors] == places
    for error in errors:
        assert error.code == "E0389"
        assert error.message == "A lambda body is one expression on the line of its '=>', not a block"
        assert error.help is not None and "local function" in error.help


@pytest.mark.parametrize(
    "source",
    [
        "let f = lambda x: int32 => match x:\n    1 => 2\n    _ => 3\nprint(f(1))\n",
        "let f = lambda x: int32 => [\n    x,\n    1]\nprint(f(1))\n",
        "let f = lambda x: bool => x ?\n    1 :\n    2\nprint(f(true))\n",
    ],
)
def test_one_expression_may_span_several_lines(source: str) -> None:
    assert _errors(source) == []
