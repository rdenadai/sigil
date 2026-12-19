from textwrap import dedent

from llvmlite import binding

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


def test_codegen_none_lambda_body_returns_void() -> None:
    source = dedent(
        """
        fn main() -> None:
            let show = lambda x: int32 -> None => print(x)
            let check = lambda x: int32 -> None => assert_eq(x, 3)
            let skip = lambda x: int32 -> None => None
            show(3)
            check(3)
            skip(3)
        """
    )
    tokens = Lexer("lambda_none.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert ir_text.count("ret void") >= 3
