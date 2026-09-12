from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_string_literal_to_global_constant() -> None:
    source = dedent(
        """
        fn main() -> None:
            let value: string = 'hello'
        """
    )
    tokens = Lexer("strings.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert "private constant [6 x i8] c\"hello\\00\"" in ir_text
    assert "getelementptr" in ir_text
