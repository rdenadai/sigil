"""A read takes a reference only when a later part of the expression can replace its variable."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser

PROGRAM = """class Box:
    pub name: string
    pub label: string = 'label'
    fn new(name: string):
        self.name = name
    fn rename(self) -> string:
        self.name := `new {{1}}`
        return 'renamed'
let G: string = `g{{1}}`
let H: string = `h{{1}}`
fn replace_g() -> string:
    G := `g{{2}}`
    return 'replaced'
fn show(a: string, b: string) -> string:
    return `{{a}} {{b}}`
fn main() -> None:
    let own = `l{{1}}`
    let box = Box(`b{{1}}`)
    print({})
"""


# Coverage: docs/examples/01-basics/07-functions.sl
@pytest.mark.parametrize(
    ("expression", "keeps"),
    [
        ("show(G, replace_g())", True),
        ("show(box.name, box.rename())", True),
        ("show(own, (own := 'x'))", True),
        ("show(G, H)", False),
        ("show(replace_g(), G)", False),
        ("show(H, replace_g())", False),
        ("show(own, replace_g())", False),
        ("show(box.label, box.rename())", False),
        ("len(G) + len(replace_g())", False),
    ],
)
def test_reference_only_for_a_replaced_read(expression: str, keeps: bool) -> None:
    source = PROGRAM.format(expression)
    ast = Parser(Lexer("replaced.sl", source.splitlines()).tokenize()).parse()
    llvm_ir = CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()

    assert ("kept_value" in llvm_ir) is keeps
