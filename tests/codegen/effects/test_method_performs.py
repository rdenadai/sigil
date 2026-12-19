"""Class methods that perform inside an expression.

Coverage program: docs/examples/04-expert/20-effects.sl.
"""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser

NAME = """
effect Name:
    fn get() -> string:
        ...

class Bag:
    items: list[string] = []
"""


def _generate(source: str) -> str:
    tokens = Lexer("methods.sl", dedent(source).splitlines()).tokenize()
    return CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate()


@pytest.mark.parametrize(
    "body",
    [
        "let s = `{perform Name.get()}`\n        self.items.append(s)",
        "print(`{v}{perform Name.get()}`)",
    ],
)
def test_method_template_with_perform_lowers_to_continuations(body: str) -> None:
    ir_text = _generate(NAME + f"    fn add(self, v: string) -> None & {{Name}}:\n        {body}\n")

    assert "Bag.add.effect.stage." in ir_text
