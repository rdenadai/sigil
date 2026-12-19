"""Class methods that perform inside an expression.

Coverage program: docs/examples/04-expert/20-effects.sl.
"""

import re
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


LOG = """
effect Log:
    fn note(msg: string) -> None:
        ...

class Base:
    fn one(self) -> int32 & {Log}:
        perform Log.note('one')
        return 1
"""


@pytest.mark.parametrize(
    "source",
    [
        LOG
        + "    fn bump(self) -> int32 & {Log}:\n        perform Log.note('bump')\n        return self.one() + 100\n",
        LOG
        + "\nclass Sub(Base):\n    override fn one(self) -> int32 & {Log}:\n"
        + "        perform Log.note('sub')\n        return 100 + super.one()\n",
    ],
)
def test_method_return_adds_an_effectful_method_call_after_a_perform(source: str) -> None:
    ir_text = _generate(source)

    assert re.search(r"(Base\.bump|Sub\.one)\.effect\.", ir_text)


@pytest.mark.parametrize(
    "body",
    ["return `{tag}{perform Name.get()}`", "let v = perform Name.get()\n        return `{tag}{v}`"],
)
def test_static_method_that_performs_lowers_to_continuations(body: str) -> None:
    ir_text = _generate(NAME + f"    static fn make(tag: string) -> string & {{Name}}:\n        {body}\n")

    assert "Bag.make.effect." in ir_text
