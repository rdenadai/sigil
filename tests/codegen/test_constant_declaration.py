from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer.lexer import Lexer
from src.parser.parser import Parser


def test_codegen_lowers_constant_declaration_in_main() -> None:
    source = dedent(
        """
        fn main() -> None:
            let counter: int32 = 0
            const limit: int32 = 100
            counter := counter + 1
            let next: int32 = counter
            print(next)
            print(limit)
        """
    )
    tokens = Lexer("constants.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert '%"limit" = alloca i32' in ir_text
    assert 'store i32 100, i32* %"limit"' in ir_text
    assert 'load i32, i32* %"limit"' in ir_text
