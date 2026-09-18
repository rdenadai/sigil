from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_list_i32_through_runtime_abi() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: list[int32] = [1, 2, 3]
        """
    )
    tokens = Lexer("lists.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call i8* @"sigil_list_new"' in ir_text
    assert 'call void @"sigil_list_release"' in ir_text
    assert 'bitcast (void (i8*, i8*)* @".sigil.typeops.int32.copy" to i8*)' in ir_text
    assert "i64 3" in ir_text
