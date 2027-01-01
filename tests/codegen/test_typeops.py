from textwrap import dedent

import pytest
from llvmlite import binding, ir

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import ArrayType, COMPLEX, INT8, INT32, STRING, OptionType, ResultType, TupleType
from src.codegen import CodeGenerator
from src.codegen.base import CodegenError
from src.lexer import Lexer
from src.parser import ASTNode, ASTType, Parser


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


def test_borrowed_tuple_with_complex_copies_string_only_once() -> None:
    source = dedent(
        """
        fn main() -> None:
            let original: tuple[complex, string] = (complex(1.0, 0.0), 'one')
            let copied: tuple[complex, string] = original
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("tuple-copy.sl", source.splitlines()).tokenize()).parse()).analyze()

    ir_text = CodeGenerator(analysis).generate()

    main_ir = ir_text.split('define i32 @"main"', maxsplit=1)[1].split("\ndefine ", maxsplit=1)[0]
    binding.parse_assembly(ir_text).verify()
    assert main_ir.count('.sigil.typeops.complex.copy"') == 2
    assert main_ir.count('call void @"sigil_string_retain"') == 2


def test_typeops_copy_inside_loop_allocates_scratch_in_entry() -> None:
    source = """fn main() -> None:
    let value: complex = complex(1.0, 2.0)
    for index in range(3):
        let copied: complex = value
        print(copied)
"""
    analysis = SemanticAnalyzer(Parser(Lexer("typeops-loop.sl", source.splitlines()).tokenize()).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    main_ir = ir_text.split('define i32 @"main"', maxsplit=1)[1].split("\ndefine ", maxsplit=1)[0]
    loop_ir = main_ir.split("for_body:", maxsplit=1)[1]
    assert 'alloca %"sigil.complex"*' not in loop_ir
    assert 'alloca %"sigil.complex"*' in main_ir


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
    analysis = SemanticAnalyzer(
        Parser(Lexer("typeops-class.sl", dedent(source).splitlines()).tokenize()).parse()
    ).analyze()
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
    ast = Parser(Lexer("typeops-variadic-tuple.sl", dedent(source).splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    ir_text = str(CodeGenerator(analysis).generate())

    binding.parse_assembly(ir_text).verify()


def test_codegen_emits_typeops_for_unit_result_elements() -> None:
    source = """
    fn main() -> None:
        let item: Result[None, string] = Ok(None)
        let values: list[Result[None, string]] = [item]
    """
    ast = Parser(Lexer("typeops-unit-result.sl", dedent(source).splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    ir_text = str(CodeGenerator(analysis).generate())

    binding.parse_assembly(ir_text).verify()


def test_codegen_emits_hash_callback_at_end_of_typeops_abi() -> None:
    source = "fn main() -> None:\n    let values: set[int32] = {1}\n"
    ast = Parser(Lexer("typeops-hash.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert '%"sigil.type_ops" = type {i64, i64, i8, i8*, i8*, i8*, i8*, i8*, i8*, i8*, i8}' in ir_text
    assert 'define i64 @".sigil.typeops.int32.hash"' in ir_text


def test_complex_typeops_copy_aborts_when_allocation_fails() -> None:
    source = "fn main() -> None:\n    let value: complex = complex(1.0, 2.0)\n"
    ast = Parser(Lexer("typeops-complex-oom.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    generator = CodeGenerator(analysis)
    generator._emit_type_ops_callbacks(COMPLEX)

    ir_text = str(generator.module)
    binding.parse_assembly(ir_text).verify()
    copy_ir = ir_text.split('define void @".sigil.typeops.complex.copy"', 1)[1].split("\ndefine ", 1)[0]

    assert "icmp eq i8*" in copy_ir
    assert 'call void @"sigil_out_of_memory"()' in copy_ir
    assert "unreachable" in copy_ir


def test_complex_values_are_not_supported_as_collection_elements_yet() -> None:
    source = "fn main() -> None:\n    let value: complex = complex(1.0, 2.0)\n"
    ast = Parser(Lexer("typeops-complex-container.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    generator = CodeGenerator(analysis)

    assert generator._type_ops_supported(COMPLEX) is False
    assert generator._type_ops_supported(ArrayType(COMPLEX, 1)) is False
    assert generator._type_ops_supported(OptionType(COMPLEX)) is False
    with pytest.raises(CodegenError, match="TypeOps does not support 'complex' yet"):
        generator._type_ops_descriptor(COMPLEX)


def test_complex_descriptor_cache_does_not_bypass_context_permission() -> None:
    source = "fn main() -> None:\n    let value: complex = complex(1.0, 2.0)\n"
    ast = Parser(Lexer("typeops-complex-cache.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    generator = CodeGenerator(analysis)
    generator._type_ops_descriptor(COMPLEX, allow_complex=True)

    with pytest.raises(CodegenError, match="TypeOps does not support 'complex' yet"):
        generator._type_ops_descriptor(COMPLEX)


def test_complex_typeops_hash_combines_components_in_order() -> None:
    source = "fn main() -> None:\n    let value: complex = complex(1.0, 2.0)\n"
    ast = Parser(Lexer("typeops-complex-hash.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    generator = CodeGenerator(analysis)
    generator._emit_type_ops_callbacks(COMPLEX)

    ir_text = str(generator.module)
    binding.parse_assembly(ir_text).verify()
    hash_ir = ir_text.split('define i64 @".sigil.typeops.complex.hash"', 1)[1].split("\ndefine ", 1)[0]

    assert hash_ir.count('call i64 @"sigil_hash_field"') == 2


def test_owned_class_field_expression_is_not_treated_as_borrowed() -> None:
    source = "fn main() -> None:\n    return None\n"
    ast = Parser(Lexer("owned-field.sl", source.splitlines()).tokenize()).parse()
    generator = CodeGenerator(SemanticAnalyzer(ast).analyze())
    field = ASTNode(type=ASTType.CLASS_MEMBER_ACCESS, value="pair", metadata={"owned_typeops_result": True})

    assert not generator._junction_expression_is_borrowed(field)


def test_aggregate_handoff_preserves_owners_from_outer_expression() -> None:
    ast = Parser(Lexer("handoff.sl", ["fn main() -> None:", "    return None"]).tokenize()).parse()
    generator = CodeGenerator(SemanticAnalyzer(ast).analyze())
    value = ir.Constant(ir.IntType(32), 7)
    generator._expression_temporaries = [(value, INT32), (value, INT8)]
    child = ASTNode(type=ASTType.INTEGER_LITERAL, value=7)
    aggregate = ASTNode(type=ASTType.TUPLE_LITERAL)

    generator._handoff_aggregate_owners(aggregate, [(child, value, INT8)], start=1)

    assert generator._expression_temporaries == [(value, INT32)]
    assert child.metadata["tuple_transferred"]


def test_variadic_tuple_acquisition_retains_and_snapshot_copies() -> None:
    ast = Parser(Lexer("variadic-ownership.sl", ["fn main() -> None:", "    return None"]).tokenize()).parse()
    generator = CodeGenerator(SemanticAnalyzer(ast).analyze())
    generator.generate()
    kind = TupleType((INT32,), variadic=True)
    llvm_type = generator._llvm_type(kind)
    acquire = ir.Function(generator.module, ir.FunctionType(ir.VoidType(), (llvm_type,)), name="acquire_variadic")
    builder = ir.IRBuilder(acquire.append_basic_block("entry"))
    generator._builder = builder
    generator._acquire_value(acquire.args[0], kind, builder)
    builder.ret_void()
    snapshot = ir.Function(generator.module, ir.FunctionType(ir.VoidType(), (llvm_type,)), name="snapshot_variadic")
    builder = ir.IRBuilder(snapshot.append_basic_block("entry"))
    generator._builder = builder
    generator._snapshot_typeops_value(snapshot.args[0], kind, builder)
    builder.ret_void()
    nested_type = OptionType(kind)
    nested_llvm_type = generator._llvm_type(nested_type)
    nested = ir.Function(
        generator.module, ir.FunctionType(nested_llvm_type, (nested_llvm_type,)), name="acquire_nested"
    )
    builder = ir.IRBuilder(nested.append_basic_block("entry"))
    nested_value = generator._acquire_value(nested.args[0], nested_type, builder)
    builder.ret(nested_value)
    result_type = ResultType(kind, TupleType((COMPLEX,), variadic=True))
    result_llvm_type = generator._llvm_type(result_type)
    result_fn = ir.Function(
        generator.module, ir.FunctionType(result_llvm_type, (result_llvm_type,)), name="acquire_result"
    )
    builder = ir.IRBuilder(result_fn.append_basic_block("entry"))
    result_value = generator._acquire_value(result_fn.args[0], result_type, builder)
    builder.ret(result_value)
    module = binding.parse_assembly(str(generator.module))
    module.verify()
    acquired = str(module.get_function("acquire_variadic"))
    copied = str(module.get_function("snapshot_variadic"))
    assert "sigil_tuple_retain" in acquired
    assert ".copy" not in acquired
    assert "tuple[int32, ...].copy" in copied
    nested_ir = str(module.get_function("acquire_nested"))
    assert "sigil_tuple_retain" in nested_ir
    assert "tuple[int32, ...].copy" not in nested_ir
    nested_blocks = {block.name: str(block) for block in module.get_function("acquire_nested").blocks}
    assert "sigil_tuple_retain" in nested_blocks["acquire_present"]
    assert "sigil_tuple_retain" not in nested_blocks["acquire_absent"]
    assert "ret { i1, ptr } %acquired_value" in nested_blocks["acquire_merge"]
    result_blocks = {block.name: str(block) for block in module.get_function("acquire_result").blocks}
    assert "sigil_tuple_retain" in result_blocks["acquire_present"]
    assert "tuple[complex, ...].copy" in result_blocks["acquire_absent"]
    assert "sigil_tuple_retain" not in result_blocks["acquire_absent"]
    assert "ret { i8, ptr, ptr } %acquired_value" in result_blocks["acquire_merge"]


def test_variadic_complex_acquisition_keeps_existing_snapshot_policy() -> None:
    ast = Parser(Lexer("variadic-complex.sl", ["fn main() -> None:", "    return None"]).tokenize()).parse()
    generator = CodeGenerator(SemanticAnalyzer(ast).analyze())
    generator.generate()
    kind = TupleType((COMPLEX,), variadic=True)
    function = ir.Function(
        generator.module, ir.FunctionType(ir.VoidType(), (generator._llvm_type(kind),)), name="acquire_complex_tail"
    )
    builder = ir.IRBuilder(function.append_basic_block("entry"))
    generator._builder = builder
    generator._acquire_value(function.args[0], kind, builder)
    builder.ret_void()
    module = binding.parse_assembly(str(generator.module))
    module.verify()
    emitted = str(module.get_function("acquire_complex_tail"))
    assert "tuple[complex, ...].copy" in emitted
    assert "sigil_tuple_retain" not in emitted


def test_aggregate_ownership_policy_is_independent_of_builder_identity() -> None:
    source = "fn main() -> None:\n    return None\n"
    ast = Parser(Lexer("typeops-ownership.sl", source.splitlines()).tokenize()).parse()
    generator = CodeGenerator(SemanticAnalyzer(ast).analyze())
    generator.generate()
    semantic_type = TupleType((COMPLEX, INT32))
    llvm_type = generator._llvm_type(semantic_type)
    function = ir.Function(generator.module, ir.FunctionType(ir.VoidType(), (llvm_type,)), name="ownership_policy")
    builder = ir.IRBuilder(function.append_basic_block("entry"))
    generator._builder = builder

    generator._acquire_value(function.args[0], semantic_type)
    builder.ret_void()

    snapshot_function = ir.Function(
        generator.module, ir.FunctionType(ir.VoidType(), (llvm_type,)), name="snapshot_policy"
    )
    snapshot_builder = ir.IRBuilder(snapshot_function.append_basic_block("entry"))
    generator._builder = snapshot_builder
    generator._snapshot_typeops_value(snapshot_function.args[0], semantic_type, snapshot_builder)
    snapshot_builder.ret_void()

    other_type = OptionType(TupleType((COMPLEX, STRING)))
    other_function = ir.Function(
        generator.module, ir.FunctionType(ir.VoidType(), (generator._llvm_type(other_type),)), name="other_builder"
    )
    other_builder = ir.IRBuilder(other_function.append_basic_block("entry"))
    generator._acquire_value(other_function.args[0], other_type, other_builder)
    assert generator._builder is snapshot_builder
    other_builder.ret_void()

    module = binding.parse_assembly(str(generator.module))
    module.verify()
    emitted = str(module.get_function("ownership_policy"))
    assert 'call void @".sigil.typeops.complex.copy"' in emitted or "call void @.sigil.typeops.complex.copy" in emitted
    assert "tuple[complex, int32].copy" not in emitted
    assert "tuple[complex, int32].copy" in str(module.get_function("snapshot_policy"))
    detached = str(module.get_function("other_builder"))
    assert "sigil_string_retain" in detached
    assert "tuple[complex, string].copy" not in detached


def test_only_plain_aggregates_omit_ownership_callbacks() -> None:
    """Coverage program: docs/examples/01-basics/06b-loops-over-pairs.sl."""
    source = """record Pair:
    data: tuple[int32, int32]

record Named:
    data: tuple[int32, string]

fn main() -> None:
    let pairs: list[Pair] = [Pair { data: (1, 2) }]
    let names: list[Named] = [Named { data: (1, 'two') }]
"""
    analysis = SemanticAnalyzer(Parser(Lexer("ops.sl", source.splitlines()).tokenize()).parse()).analyze()
    text = CodeGenerator(analysis).generate()
    binding.parse_assembly(text).verify()
    for name, plain in [("Pair", True), ("Named", False)]:
        descriptor = text.split(f'@".sigil.typeops.{name}" = internal constant', 1)[1].splitlines()[0]
        assert ("i8* null, i8* null, i8* null" in descriptor) == plain
