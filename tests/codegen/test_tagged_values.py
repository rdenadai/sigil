from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def generate(source: str) -> str:
    tokens = Lexer("tagged.sl", dedent(source).splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    return CodeGenerator(analysis).generate()


def test_codegen_lowers_option_none_as_tagged_value() -> None:
    ir_text = generate("fn main() -> None:\n    let value: Option[int32] = None")

    assert "{i1, i32}" in ir_text
    assert "store {i1, i32}" in ir_text


def test_codegen_lowers_result_ok_as_tagged_value() -> None:
    ir_text = generate("fn main() -> None:\n    let value: Result[int32, int32] = Ok(7)")

    assert "{i1, i32}" in ir_text
    assert "store {i1, i32}" in ir_text
