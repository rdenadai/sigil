import ctypes
from textwrap import dedent

import pytest
from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_integer_union_injection() -> None:
    source = dedent(
        """
        fn main() -> None:
            let value: Union[int32, int64] = 42
        """
    )
    tokens = Lexer("union_codegen.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert "store {i8, i64}" in ir_text


@pytest.mark.parametrize(("kind", "tag"), [("union[int32, int64]", 0), ("union[bool, int64]", 1)])
def test_integer_union_injection_preserves_signed_runtime_value(kind: str, tag: int) -> None:
    source = """fn encode(value: int32) -> (KIND):
    return value
""".replace("KIND", kind)
    analysis = SemanticAnalyzer(Parser(Lexer("union_codegen.sl", source.splitlines()).tokenize()).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()
    ir_text += """
define void @encode_into({i8, i64}* %out, i32 %value) {
entry:
    %result = call {i8, i64} @sigil__encode(i8* null, i32 %value)
    store {i8, i64} %result, {i8, i64}* %out
    ret void
}
"""
    module = binding.parse_assembly(ir_text)
    module.verify()
    engine = binding.create_mcjit_compiler(module, binding.Target.from_default_triple().create_target_machine())
    engine.finalize_object()

    class UnionValue(ctypes.Structure):
        _fields_ = [("tag", ctypes.c_uint8), ("payload", ctypes.c_int64)]

    address = engine.get_function_address("encode_into")
    assert address
    value = UnionValue()
    ctypes.CFUNCTYPE(None, ctypes.POINTER(UnionValue), ctypes.c_int32)(address)(ctypes.byref(value), -42)
    assert (value.tag, value.payload) == (tag, -42)


def test_boolean_union_injection_preserves_runtime_value() -> None:
    source = """fn encode(value: bool) -> (union[bool, int32]):
    return value
"""
    analysis = SemanticAnalyzer(Parser(Lexer("union_codegen.sl", source.splitlines()).tokenize()).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()
    ir_text += """
define void @encode_into({i8, i64}* %out, i1 %value) {
entry:
    %result = call {i8, i64} @sigil__encode(i8* null, i1 %value)
    store {i8, i64} %result, {i8, i64}* %out
    ret void
}
"""
    module = binding.parse_assembly(ir_text)
    module.verify()
    engine = binding.create_mcjit_compiler(module, binding.Target.from_default_triple().create_target_machine())
    engine.finalize_object()

    class UnionValue(ctypes.Structure):
        _fields_ = [("tag", ctypes.c_uint8), ("payload", ctypes.c_uint64)]

    address = engine.get_function_address("encode_into")
    assert address
    encode = ctypes.CFUNCTYPE(None, ctypes.POINTER(UnionValue), ctypes.c_bool)(address)
    for boolean in (False, True):
        value = UnionValue()
        encode(ctypes.byref(value), boolean)
        assert (value.tag, value.payload) == (0, int(boolean))


def test_integer_union_injection_widens_to_int64() -> None:
    source = """fn encode(value: int32) -> (union[bool, int64]):
    return value
"""
    analysis = SemanticAnalyzer(Parser(Lexer("union_codegen.sl", source.splitlines()).tokenize()).parse()).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_float_union_injection_widens_float32() -> None:
    source = """fn encode(value: float32) -> (union[bool, float64]):
    return value
"""
    analysis = SemanticAnalyzer(Parser(Lexer("union_codegen.sl", source.splitlines()).tokenize()).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir_text).verify()
    assert "fpext float" in ir_text


def test_byte_union_injection_widens_to_int32_unsigned() -> None:
    source = """fn encode(value: byte) -> (union[bool, int32]):
    return value
"""
    analysis = SemanticAnalyzer(Parser(Lexer("union_codegen.sl", source.splitlines()).tokenize()).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir_text).verify()
    assert "zext i8" in ir_text


def test_integer_union_injection_converts_to_float64() -> None:
    source = """fn encode(value: int32) -> (union[bool, float64]):
    return value
"""
    analysis = SemanticAnalyzer(Parser(Lexer("union_codegen.sl", source.splitlines()).tokenize()).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir_text).verify()
    assert "sitofp i32" in ir_text


def test_integer_union_injection_converts_to_complex() -> None:
    source = """fn encode(value: int32) -> (union[bool, complex]):
    return value
"""
    analysis = SemanticAnalyzer(Parser(Lexer("union_codegen.sl", source.splitlines()).tokenize()).parse()).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


@pytest.mark.parametrize(
    ("kind", "argument_type", "ctype", "value", "payload"),
    [
        ("int8", "i8", ctypes.c_int8, -7, -7),
        ("byte", "i8", ctypes.c_uint8, 255, 255),
        ("char", "i32", ctypes.c_uint32, 128578, 128578),
    ],
)
def test_small_primitive_union_preserves_payload(kind, argument_type, ctype, value, payload) -> None:
    source = f"fn encode(value: {kind}) -> (union[bool, {kind}]):\n    return value\n"
    analysis = SemanticAnalyzer(Parser(Lexer("union_codegen.sl", source.splitlines()).tokenize()).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()
    ir_text += f"""
define void @encode_into({{i8, i64}}* %out, {argument_type} %value) {{
entry:
    %result = call {{i8, i64}} @sigil__encode(i8* null, {argument_type} %value)
    store {{i8, i64}} %result, {{i8, i64}}* %out
    ret void
}}
"""
    module = binding.parse_assembly(ir_text)
    module.verify()
    engine = binding.create_mcjit_compiler(module, binding.Target.from_default_triple().create_target_machine())
    engine.finalize_object()

    class UnionValue(ctypes.Structure):
        _fields_ = [("tag", ctypes.c_uint8), ("payload", ctypes.c_int64)]

    output = UnionValue()
    encode = ctypes.CFUNCTYPE(None, ctypes.POINTER(UnionValue), ctype)(engine.get_function_address("encode_into"))
    encode(ctypes.byref(output), value)
    assert (output.tag, output.payload) == (1, payload)


@pytest.mark.parametrize("kind", ["int8", "byte", "char"])
def test_small_primitive_union_in_effect_operation(kind: str) -> None:
    source = f"""effect Choice:
    fn pick() -> union[bool, {kind}]:
        ...

fn choose() -> (union[bool, {kind}]) & {{Choice}}:
    return perform Choice.pick()
"""
    analysis = SemanticAnalyzer(Parser(Lexer("union_codegen.sl", source.splitlines()).tokenize()).parse()).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()
