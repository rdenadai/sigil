from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_immutable_int32_array() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: array[int32] = ![1, 2, 3]
        """
    )
    tokens = Lexer("arrays.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert "alloca [3 x i32]" in ir_text
    assert "store [3 x i32] [i32 1, i32 2, i32 3]" in ir_text
