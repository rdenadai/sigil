from textwrap import dedent

import pytest
from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import ArrayType, INT8, INT32, OptionType, TupleType
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_emits_typeops_descriptor_for_list_element() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: list[int32] = [1, 2]
        """
    )
    ast = Parser(Lexer("typeops.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert '%"sigil.type_ops" = type' in ir_text
    assert '@".sigil.typeops.int32" = internal constant %"sigil.type_ops"' in ir_text


def test_codegen_emits_typeops_for_static_array_list_elements() -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: list[array[int32, 2]] = [![1, 2]]
        """
    )
    ast = Parser(Lexer("typeops-array.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert '@".sigil.typeops.array[int32, 2]" = internal constant %"sigil.type_ops"' in ir_text
    assert 'define void @".sigil.typeops.array[int32, 2].copy"' in ir_text


def test_class_typeops_copy_declares_owned_snapshot() -> None:
    source = """
    class Item:
        value: int32

    fn main() -> None:
        let values: list[Item] = []
    """
    analysis = SemanticAnalyzer(Parser(Lexer("typeops-class.sl", source.splitlines()).tokenize()).parse()).analyze()
    generator = CodeGenerator(analysis)
    ir_text = generator.generate()

    descriptor = ir_text.split('@".sigil.typeops.Item" = internal constant', 1)[1].split("\n", 1)[0]
    assert "i8 1" in descriptor


@pytest.mark.parametrize(
    ("element_type", "size", "alignment", "child_callback"),
    [
        (OptionType(INT32), 8, 4, ".sigil.typeops.int32"),
        (TupleType((INT8, INT32)), 8, 4, ".sigil.typeops.int8"),
    ],
)
def test_codegen_emits_recursive_typeops_for_compound_list_elements(
    element_type: object, size: int, alignment: int, child_callback: str
) -> None:
    source = "fn main() -> None:\n    let values: list[int32] = [1]\n"
    ast = Parser(Lexer("typeops-compound.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    generator = CodeGenerator(analysis)
    generator._type_ops_descriptor(element_type)
    ir_text = str(generator.module)

    binding.parse_assembly(ir_text).verify()
    marker = f'@".sigil.typeops.{element_type}" = internal constant %"sigil.type_ops"'
    assert marker in ir_text
    descriptor_ir = ir_text[ir_text.index(marker) :]
    assert f"i64 {size}, i64 {alignment}" in descriptor_ir
    for operation in ("copy", "retain", "release", "freeze", "equal", "hash"):
        assert f"{child_callback}.{operation}" in ir_text


def test_codegen_does_not_reemit_shared_typeops_callbacks() -> None:
    source = "fn main() -> None:\n    let values: list[int32] = [1]\n"
    ast = Parser(Lexer("typeops-cache.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    generator = CodeGenerator(analysis)

    generator._type_ops_descriptor(ArrayType(INT32, 2))
    generator._type_ops_descriptor(TupleType((INT32, INT32)))

    ir_text = str(generator.module)
    callback = 'define void @".sigil.typeops.int32.copy"'
    callback_ir = ir_text[ir_text.index(callback) :]
    callback_ir = callback_ir[: callback_ir.find("\ndefine ", 1)]
    assert callback_ir.count("entry:") == 1


def test_codegen_uses_handle_typeops_for_variadic_tuple_elements() -> None:
    source = """
    fn main() -> None:
        let values: list[tuple[int32, ...]] = [(1, 2)]
    """
    ast = Parser(Lexer("typeops-variadic-tuple.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    ir_text = str(CodeGenerator(analysis).generate())

    binding.parse_assembly(ir_text).verify()


def test_codegen_emits_typeops_for_unit_result_elements() -> None:
    source = """
    fn main() -> None:
        let item: Result[None, string] = Ok(None)
        let values: list[Result[None, string]] = [item]
    """
    ast = Parser(Lexer("typeops-unit-result.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    ir_text = str(CodeGenerator(analysis).generate())

    binding.parse_assembly(ir_text).verify()


def test_codegen_emits_hash_callback_at_end_of_typeops_abi() -> None:
    source = "fn main() -> None:\n    let values: set[int32] = {1}\n"
    ast = Parser(Lexer("typeops-hash.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert '%"sigil.type_ops" = type {i64, i64, i8, i8*, i8*, i8*, i8*, i8*, i8*, i8*}' in ir_text
    assert 'define i64 @".sigil.typeops.int32.hash"' in ir_text
