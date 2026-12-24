"""Classes with and without `equals` in the generated code, as in 03-advanced/16f-equality-and-hashing.sl."""

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser

SOURCE = """
class Plain:
    pub size: int32 = 1
{methods}
class Child(Plain):
    pub more: int32 = 1

fn main() -> None:
    let a = Plain()
    let items = [a, Plain()]
    let seen = {{a, a}}
    print(a == a)
    print(a in items)
    print(seen.contains(a))
"""
METHODS = """    pub fn equals(self, other: Self) -> bool:
        return self.size == other.size
    pub fn hash(self) -> int64:
        return int64(self.size)
"""


def generate(source: str) -> str:
    program = Parser(Lexer("equality.sl", source.splitlines()).tokenize()).parse()
    return str(CodeGenerator(SemanticAnalyzer(program).analyze()).generate())


def test_only_a_class_with_equals_pays_for_it() -> None:
    plain = generate(SOURCE.format(methods=""))
    compared = generate(SOURCE.format(methods=METHODS))
    for name in ("sigil.class.tag", "method_result"):
        assert name not in plain
    assert "method_result" in compared
