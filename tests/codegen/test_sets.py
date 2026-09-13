from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_set_i32_through_runtime_abi() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: set[int32] = {1, 2, 2}
        """
    )
    tokens = Lexer("sets.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call %"sigil.set.i32"* @"sigil_set_i32_new"' in ir_text
    assert 'call void @"sigil_set_i32_release"' in ir_text


def test_codegen_lowers_float64_and_bool_sets() -> None:
    source = dedent(
        """
        fn main() -> None:
            let numbers: set[float64] = {1.0, 2.0}
            let flags: set[bool] = {true, false}
        """
    )
    tokens = Lexer("primitive_sets.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call %"sigil.set.f64"* @"sigil_set_f64_new"' in ir_text
    assert 'call %"sigil.set.bool"* @"sigil_set_bool_new"' in ir_text
