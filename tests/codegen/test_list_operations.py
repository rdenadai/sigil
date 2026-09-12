from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_list_append_and_len() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: list[int32] = [1]
            values.append(2)
            let size: int64 = values.len()
            let first: int32 = values.get(0)
        """
    )
    tokens = Lexer("list_operations.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call void @"sigil_list_i32_append"' in ir_text
    assert 'call i64 @"sigil_list_i32_len"' in ir_text
    assert 'call i32 @"sigil_list_i32_get"' in ir_text


def test_codegen_lowers_float32_list_runtime() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: list[float32] = [1.0]
            values.append(2.0)
            let first: float32 = values.get(0)
        """
    )
    tokens = Lexer("float_lists.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call %"sigil.list.f32"* @"sigil_list_f32_new"' in ir_text
    assert 'call void @"sigil_list_f32_append"' in ir_text
    assert 'call float @"sigil_list_f32_get"' in ir_text


def test_codegen_lowers_wider_primitive_lists() -> None:
    source = dedent(
        """
        fn main() -> None:
            let integers: list[int64] = [1]
            integers.append(2)
            let precise: list[float64] = [1.0]
            precise.append(2.0)
            let flags: list[bool] = [true]
            flags.append(false)
        """
    )
    tokens = Lexer("wide_lists.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call %"sigil.list.i64"* @"sigil_list_i64_new"' in ir_text
    assert 'call void @"sigil_list_i64_append"' in ir_text
    assert 'call %"sigil.list.f64"* @"sigil_list_f64_new"' in ir_text
    assert 'call void @"sigil_list_f64_append"' in ir_text
    assert 'call %"sigil.list.bool"* @"sigil_list_bool_new"' in ir_text
