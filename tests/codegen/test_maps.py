from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_string_int_map_through_runtime_abi() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: map[string, int32] = {'a': 1, 'b': 2}
        """
    )
    tokens = Lexer("maps.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call %"sigil.map.string.i32"* @"sigil_map_string_i32_new"' in ir_text
    assert 'call void @"sigil_map_string_i32_release"' in ir_text


def test_codegen_lowers_wider_primitive_maps() -> None:
    source = dedent(
        """
        fn main() -> None:
            let integers: map[int64, int64] = {1: 10}
            let precise: map[float64, float64] = {1.0: 10.0}
            let flags: map[bool, bool] = {true: false}
        """
    )
    tokens = Lexer("primitive_maps.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call %"sigil.map.i64.i64"* @"sigil_map_i64_i64_new"' in ir_text
    assert 'call %"sigil.map.f64.f64"* @"sigil_map_f64_f64_new"' in ir_text
    assert 'call %"sigil.map.bool.bool"* @"sigil_map_bool_bool_new"' in ir_text


def test_codegen_lowers_string_int_map_get_and_set() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: map[string, int32] = {'key': 0}
            let current: int32 = values.get('key', 0)
            values.set('key', current + 1)
        """
    )
    tokens = Lexer("map_operations.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call i32 @"sigil_map_string_i32_get"' in ir_text
    assert 'call void @"sigil_map_string_i32_set"' in ir_text
