from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_reports_captured_lambda_boundary() -> None:
    source = dedent(
        """
        fn main() -> None:
            let offset: int32 = 1
            let operation = lambda x: int32 -> int32 => x + offset
            let value: int32 = operation(2)
        """
    )
    tokens = Lexer("captured_lambda.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()

    ir_text = CodeGenerator(analysis).generate()

    assert 'define i32 @"lambda.0"(i8*' in ir_text
    assert "insertvalue {i32 (i8*, i32)*, i8*}" in ir_text
    assert 'call i32 %"closure_function.1"(i8*' in ir_text
    assert 'call void @"sigil_closure_release"' in ir_text
