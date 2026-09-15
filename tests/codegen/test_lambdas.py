from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_non_capturing_lambda() -> None:
    source = dedent(
        """
        fn main() -> None:
            let operation = lambda x: int32 -> int32 => x + 1
            let value: int32 = operation(2)
        """
    )
    tokens = Lexer("lambda_codegen.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'define i32 @"lambda.0"(i8*' in ir_text
    assert "insertvalue {i32 (i8*, i32)*, i8*}" in ir_text
    assert "call i32 " in ir_text
    assert '(i8* %"closure_environment", i32 2)' in ir_text
