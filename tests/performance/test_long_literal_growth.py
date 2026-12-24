"""The code for a long literal does not grow with its length (docs/examples/02-intermediate/08-collections.sl)."""

from collections.abc import Callable

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser

pytestmark = pytest.mark.performance

DECLARATIONS = "record Row:\n    name: string\n    id: int32\nenum E:\n    A { v: string }\n    B\n"


def _instructions(kind: str, brackets: str, element: Callable[[int], str], count: int) -> int:
    literal = f"{brackets[:-1]}{', '.join(map(element, range(count)))}{brackets[-1]}"
    lines = f"{DECLARATIONS}fn main() -> None:\n    let value: {kind} = {literal}\n".splitlines()
    ast = Parser(Lexer("growth.sl", lines).tokenize(), lines).parse()
    code = str(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    return sum(line.startswith("  ") for line in code.splitlines())


@pytest.mark.parametrize(
    ("kind", "brackets", "element"),
    [
        ("list[string]", "[]", lambda i: f"'s{i}'"),
        ("list[int64]", "[]", lambda i: f"{i * (-1) ** i}"),
        ("list[Option[string]]", "[]", lambda i: f"'s{i}'" if i % 3 else "None"),
        ("tuple[string, ...]", "()", lambda i: f"'s{i}'"),
        ("set[tuple[string, bool]]", "{}", lambda i: f"('s{i}', true)"),
        ("map[string, list[int32]]", "{}", lambda i: f"'s{i}': [{i}, 1]"),
        ("list[Row]", "[]", lambda i: f"Row {{ name: 's{i}', id: {i} }}"),
        ("list[E]", "[]", lambda i: f"E.A {{ v: 's{i}' }}" if i % 2 else "E.B"),
    ],
)
def test_a_long_literal_needs_the_same_code_for_any_length(
    kind: str, brackets: str, element: Callable[[int], str]
) -> None:
    assert _instructions(kind, brackets, element, 100) == _instructions(kind, brackets, element, 800)


def test_a_short_literal_is_built_in_place() -> None:
    sizes = [_instructions("list[string]", "[]", lambda i: f"'s{i}'", count) for count in (10, 20, 30)]
    assert sizes[2] - sizes[1] == sizes[1] - sizes[0] > 0
