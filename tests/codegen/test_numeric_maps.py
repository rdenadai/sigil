from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_int32_map() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: map[int32, int32] = {1: 10, 2: 20}
        """
    )
    tokens = Lexer("numeric_maps.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call i8* @"sigil_map_new"' in ir_text


def test_codegen_lowers_int32_map_get_and_set() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: map[int32, int32] = {1: 10}
            let value: int32 = values.get(1, 0)
            values.set(1, value)
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("numeric_map_ops.sl", source.splitlines()).tokenize()).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert '@"sigil_map_get"' in ir_text
    assert '@"sigil_map_set"' in ir_text
