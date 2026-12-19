"""Method-call arguments that perform inside a template, a ternary or `and`.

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
    fn add(self, v: string) -> None & {Name}:
        self.items.append(`{v}:{perform Name.get()}`)

fn work(c: bool, xs: list[string], m: map[string, string]) -> None & {Name}:
"""


def _generate(source: str) -> str:
    tokens = Lexer("arguments.sl", dedent(source).splitlines()).tokenize()
    return CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate()


@pytest.mark.parametrize(
    "statement",
    [
        "xs.append(`{perform Name.get()}`)",
        "m.set('k', `{perform Name.get()}`)",
        "xs.append(c ? perform Name.get() : 'z')",
        "xs.append(c and perform Name.get() == 'N' ? 'y' : 'n')",
        "let v = c and perform Name.get() == 'N' ? 'y' : 'n'",
    ],
)
def test_method_argument_with_nested_perform_lowers_to_continuations(statement: str) -> None:
    ir_text = _generate(NAME + f"    {statement}\n")

    assert "sigil__work.effect." in ir_text


@pytest.mark.parametrize(
    "statement",
    [
        "let t: bool = c and (perform Name.get() == 'N' ? true : false)",
        "let t: bool = c or (perform Name.get() == 'N' ? true : false)",
        "xs.append(c ? 'a' : (perform Name.get() == 'N' ? 'b' : 'c'))",
    ],
)
def test_ternary_with_performing_condition_in_a_branch_lowers_to_continuations(statement: str) -> None:
    # Such a ternary may not run, so its condition is not bound before the statement.
    ir_text = _generate(NAME + f"    {statement}\n")

    assert "sigil__work.effect." in ir_text


def test_method_template_argument_in_a_class_method_lowers_to_continuations() -> None:
    assert "Bag.add.effect." in _generate(NAME + "    xs.append('a')\n")


@pytest.mark.parametrize(
    ("declaration", "statement"),
    [
        ("let g: map[string, list[string]] = {'k': []}", "g.get('k', []).append(perform Name.get())"),
        ("let b = Bag()", "b.me().items.append(perform Name.get())"),
        ("let rows: list[list[string]] = [[]]", "rows.get(0).append(perform Name.get())"),
    ],
)
def test_member_chain_through_a_call_with_performed_argument_lowers(declaration: str, statement: str) -> None:
    source = NAME + f"    {declaration}\n    {statement}\n"
    source = source.replace("class Bag:\n", "class Bag:\n    fn me(self) -> Bag:\n        return self\n")

    assert "sigil__work.effect." in _generate(source)
