"""Complex frame copying for docs/examples/04-expert/20-effects.sl."""

import ctypes
import struct

import pytest
from llvmlite import binding, ir

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import COMPLEX, FLOAT32, FLOAT64, INT32, OptionType, TupleType, UnionType
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


class ComplexValue(ctypes.Structure):
    _fields_ = [("real", ctypes.c_double), ("imaginary", ctypes.c_double)]


# The callbacks run here without the runtime, and no allocation fails.
OUT_OF_MEMORY = ctypes.CFUNCTYPE(None)(lambda: None)
binding.add_symbol("sigil_out_of_memory", ctypes.cast(OUT_OF_MEMORY, ctypes.c_void_p).value)
HASH_FIELD = ctypes.CFUNCTYPE(ctypes.c_uint64, ctypes.c_uint64, ctypes.c_uint64)(
    lambda hash_value, field: hash_value * 1099511628211 % 2**64 ^ field
)
binding.add_symbol("sigil_hash_field", ctypes.cast(HASH_FIELD, ctypes.c_void_p).value)


class OptionalComplex(ctypes.Structure):
    _fields_ = [("present", ctypes.c_bool), ("value", ctypes.POINTER(ComplexValue))]


class ComplexTuple(ctypes.Structure):
    _fields_ = [("number", ctypes.c_int32), ("complex", OptionalComplex)]


@pytest.mark.parametrize(("kind", "fmt"), [(FLOAT32, "f"), (FLOAT64, "d")])
def test_complex_float_union_typeops_preserve_float_bits(kind, fmt: str) -> None:
    source = "fn main() -> None:\n    return None\n"
    analysis = SemanticAnalyzer(Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()).analyze()
    generator = CodeGenerator(analysis)
    union = UnionType((kind, COMPLEX))
    callbacks = generator._emit_union_type_ops(union)
    for callback in callbacks:
        callback.linkage = "external"
    module = binding.parse_assembly(str(generator.module))
    module.verify()
    engine = binding.create_mcjit_compiler(module, binding.Target.from_default_triple().create_target_machine())
    engine.finalize_object()

    class UnionValue(ctypes.Structure):
        _fields_ = [("tag", ctypes.c_uint8), ("payload", ctypes.c_uint64), ("complex", ComplexValue)]

    copy = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)(engine.get_function_address(callbacks[0].name))
    equal = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(
        engine.get_function_address(callbacks[4].name)
    )
    hash_value = ctypes.CFUNCTYPE(ctypes.c_uint64, ctypes.c_void_p)(engine.get_function_address(callbacks[5].name))

    def bits(value: float) -> int:
        return int.from_bytes(struct.pack("=" + fmt, value), "little")

    first = UnionValue(union.members.index(kind), bits(-3.5))
    copied = UnionValue()
    copy(ctypes.byref(copied), ctypes.byref(first))
    assert (copied.tag, copied.payload) == (first.tag, first.payload)
    assert equal(ctypes.byref(first), ctypes.byref(copied))
    zero = UnionValue(first.tag, bits(0.0))
    negative_zero = UnionValue(first.tag, bits(-0.0))
    assert equal(ctypes.byref(zero), ctypes.byref(negative_zero))
    assert hash_value(ctypes.byref(zero)) == hash_value(ctypes.byref(negative_zero))


def test_complex_union_typeops_copy_and_compare_active_arm() -> None:
    source = "fn main() -> None:\n    return None\n"
    analysis = SemanticAnalyzer(Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()).analyze()
    generator = CodeGenerator(analysis)
    kind = UnionType((INT32, COMPLEX))
    # The complex member sits inline after the scalar payload, so the union owns no pointer.
    assert generator._type_ops_size(kind) == 32
    assert generator._type_ops_alignment(kind) == 8
    assert generator._type_ops_llvm_type(kind) == generator._llvm_type(kind)
    callbacks = generator._emit_union_type_ops(kind)
    for callback in callbacks:
        callback.linkage = "external"
    module = binding.parse_assembly(str(generator.module))
    module.verify()
    engine = binding.create_mcjit_compiler(module, binding.Target.from_default_triple().create_target_machine())
    engine.finalize_object()

    class UnionValue(ctypes.Structure):
        _fields_ = [("tag", ctypes.c_uint8), ("payload", ctypes.c_uint64), ("complex", ComplexValue)]

    copy = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)(engine.get_function_address(callbacks[0].name))
    release = ctypes.CFUNCTYPE(None, ctypes.c_void_p)(engine.get_function_address(callbacks[2].name))
    equal = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(
        engine.get_function_address(callbacks[4].name)
    )
    complex_tag = kind.members.index(COMPLEX)
    first = UnionValue(complex_tag, 0, ComplexValue(1.0, 2.0))
    second = UnionValue()
    copy(ctypes.byref(second), ctypes.byref(first))
    assert (second.tag, second.complex.real, second.complex.imaginary) == (complex_tag, 1.0, 2.0)
    assert equal(ctypes.byref(first), ctypes.byref(second))
    integer = UnionValue(kind.members.index(INT32), 7)
    assert not equal(ctypes.byref(first), ctypes.byref(integer))
    first.complex.real = 9.0
    assert not equal(ctypes.byref(first), ctypes.byref(second))
    release(ctypes.byref(second))
    integer = UnionValue(kind.members.index(INT32), ctypes.c_uint64(-7).value)
    copy(ctypes.byref(second), ctypes.byref(integer))
    assert (second.tag, second.payload) == (integer.tag, integer.payload)


def test_tuple_with_optional_complex_frame_clones_active_payload() -> None:
    source = "fn main() -> None:\n    return None\n"
    analysis = SemanticAnalyzer(Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()).analyze()
    generator = CodeGenerator(analysis)
    anchor = ir.Function(generator.module, ir.FunctionType(ir.VoidType(), ()), name="anchor")
    generator._builder = ir.IRBuilder(anchor.append_basic_block("entry"))
    kind = TupleType((INT32, OptionType(COMPLEX)))
    frame = ir.LiteralStructType([generator._llvm_type(kind)])
    assert generator._cps_frame_has_managed_values((kind,))
    generator._emit_effect_frame_callback(frame, [(None, kind)], "tuple_retain", retain=True).linkage = "external"
    generator._emit_effect_frame_callback(frame, [(None, kind)], "tuple_release", retain=False).linkage = "external"
    generator._builder.ret_void()

    module = binding.parse_assembly(str(generator.module))
    module.verify()
    engine = binding.create_mcjit_compiler(module, binding.Target.from_default_triple().create_target_machine())
    engine.finalize_object()
    callback = ctypes.CFUNCTYPE(None, ctypes.c_void_p)
    retain_address = engine.get_function_address("tuple_retain")
    release_address = engine.get_function_address("tuple_release")
    assert retain_address and release_address
    original = ComplexValue(1.0, 2.0)
    frame_value = ComplexTuple(7, OptionalComplex(True, ctypes.pointer(original)))
    callback(retain_address)(ctypes.byref(frame_value))
    original.real = 9.0
    assert frame_value.number == 7
    assert frame_value.complex.value.contents.real == 1.0
    callback(release_address)(ctypes.byref(frame_value))


@pytest.mark.parametrize("optional", [False, True])
def test_complex_effect_frame_callbacks_copy_each_clone(optional: bool) -> None:
    source = "fn main() -> None:\n    return None\n"
    analysis = SemanticAnalyzer(Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()).analyze()
    generator = CodeGenerator(analysis)
    anchor = ir.Function(generator.module, ir.FunctionType(ir.VoidType(), ()), name="anchor")
    generator._builder = ir.IRBuilder(anchor.append_basic_block("entry"))
    kind = OptionType(COMPLEX) if optional else COMPLEX
    field = generator._llvm_type(kind)
    frame = ir.LiteralStructType([field])
    generator._emit_effect_frame_callback(frame, [(None, kind)], "frame_retain", retain=True).linkage = "external"
    generator._emit_effect_frame_callback(frame, [(None, kind)], "frame_release", retain=False).linkage = "external"
    generator._builder.ret_void()

    module = binding.parse_assembly(str(generator.module))
    module.verify()
    engine = binding.create_mcjit_compiler(module, binding.Target.from_default_triple().create_target_machine())
    engine.finalize_object()
    callback = ctypes.CFUNCTYPE(None, ctypes.c_void_p)
    retain_address = engine.get_function_address("frame_retain")
    release_address = engine.get_function_address("frame_release")
    assert retain_address and release_address
    retain = callback(retain_address)
    release = callback(release_address)

    original = ComplexValue(1.0, 2.0)
    pointer = ctypes.pointer(original)
    frame_type = type(
        "Frame", (ctypes.Structure,), {"_fields_": [("value", OptionalComplex if optional else type(pointer))]}
    )
    first = frame_type(OptionalComplex(True, pointer) if optional else pointer)
    second = frame_type(OptionalComplex(True, pointer) if optional else pointer)
    retain(ctypes.byref(first))
    retain(ctypes.byref(second))
    first_value = first.value.value if optional else first.value
    second_value = second.value.value if optional else second.value
    assert ctypes.addressof(first_value.contents) != ctypes.addressof(original)
    assert ctypes.addressof(second_value.contents) != ctypes.addressof(first_value.contents)
    original.real = 9.0
    assert (first_value.contents.real, second_value.contents.real) == (1.0, 1.0)
    release(ctypes.byref(first))
    release(ctypes.byref(second))
    if optional:
        absent = frame_type(OptionalComplex(False, None))
        retain(ctypes.byref(absent))
        assert not absent.value.present
        release(ctypes.byref(absent))


def test_complex_effect_frame_callbacks_accept_null() -> None:
    source = "fn main() -> None:\n    return None\n"
    analysis = SemanticAnalyzer(Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()).analyze()
    generator = CodeGenerator(analysis)
    anchor = ir.Function(generator.module, ir.FunctionType(ir.VoidType(), ()), name="anchor")
    generator._builder = ir.IRBuilder(anchor.append_basic_block("entry"))
    frame = ir.LiteralStructType([generator._llvm_type(COMPLEX)])
    generator._emit_effect_frame_callback(
        frame, [(None, COMPLEX)], "frame_retain_null", retain=True
    ).linkage = "external"
    generator._emit_effect_frame_callback(
        frame, [(None, COMPLEX)], "frame_release_null", retain=False
    ).linkage = "external"
    generator._builder.ret_void()

    module = binding.parse_assembly(str(generator.module))
    module.verify()
    engine = binding.create_mcjit_compiler(module, binding.Target.from_default_triple().create_target_machine())
    engine.finalize_object()
    callback = ctypes.CFUNCTYPE(None, ctypes.c_void_p)
    slot = ctypes.c_void_p()
    retain_address = engine.get_function_address("frame_retain_null")
    release_address = engine.get_function_address("frame_release_null")
    assert retain_address and release_address
    callback(retain_address)(ctypes.byref(slot))
    callback(release_address)(ctypes.byref(slot))
