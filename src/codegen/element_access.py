"""Access to the numbers of an array or a list without a call into the C runtime.

Each access is a call of a small function in the program, which the optimizer puts in the place of the call. It reads the
storage only when the runtime would accept the access. Mutation refusals still use the runtime to report their reason.
"""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import BOOL, BYTE, CHAR, FLOAT32, FLOAT64, INT8, INT32, INT64, SemanticType

_POINTER = ir.IntType(8).as_pointer()
_FLAG = ir.IntType(8)
_LENGTH = ir.IntType(64)
_FIELD = ir.IntType(32)

# `sigil_type_ops` in src/runtime/runtime_internal.h: the size, the alignment, a flag, seven functions and a flag.
_TYPE_OPS = ir.LiteralStructType([_LENGTH, _LENGTH, _FLAG, *[_POINTER] * 7, _FLAG])

# The storage of `sigil_array` in containers_internal.h and of `sigil_list` in lists_internal.h, and the places of the
# fields that compiled code reads. tests/e2e/test_native_element_storage.py compares them with the C structures.
HEADERS = {
    "array": ir.LiteralStructType([_LENGTH, _LENGTH, _LENGTH, _FLAG, _FIELD, _TYPE_OPS, _POINTER]),
    "list": ir.LiteralStructType([_LENGTH, _LENGTH, _LENGTH, _LENGTH, _FLAG, _FIELD, _TYPE_OPS, _POINTER]),
}
FIELDS = {
    "array": {"length": 1, "mutation_version": 2, "frozen": 3, "held": 4, "ops": 5, "data": 6},
    "list": {"length": 1, "mutation_version": 3, "frozen": 4, "held": 5, "ops": 6, "data": 7},
}

# The elements that own nothing, so that a copy of the bits is a copy of the value.
PLAIN_ELEMENTS = frozenset({BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64})


def access_function(codegen: Any, owner: str, operation: str, element: SemanticType) -> ir.Function:
    """The function that gets or sets an element by its index, with the arguments and the status of the runtime.

    `owner` is "array", "list" or "set"; the elements of a set always go through the runtime.
    """
    signature = ir.FunctionType(_FLAG, (_POINTER, _LENGTH, _POINTER))
    if owner not in HEADERS or element not in PLAIN_ELEMENTS:
        return _declared(codegen.module, f"sigil_{owner}_{operation}", _FLAG, signature.args)
    name = f".sigil.{owner}.{operation}.{element}"
    function = codegen.module.globals.get(name)
    if function is None:
        function = _new_inline_function(codegen.module, name, signature)
        layout = codegen._collection_element_llvm_type(element)
        _emit_access(function, owner, operation, layout)
    return function


def length_function(module: ir.Module, owner: str) -> ir.Function:
    """The function that returns the length of an "array", a "list" or a "set"."""
    if owner not in HEADERS:
        return _declared(module, f"sigil_{owner}_len", _LENGTH, (_POINTER,))
    name = f".sigil.{owner}.len"
    function = module.globals.get(name)
    if function is None:
        function = _new_inline_function(module, name, ir.FunctionType(_LENGTH, (_POINTER,)))
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        with builder.if_then(_is_null(builder, function.args[0])):
            builder.ret(_LENGTH(0))
        builder.ret(builder.load(_field(builder, function.args[0], owner, "length"), name="length"))
    return function


def _emit_access(function: ir.Function, owner: str, operation: str, layout: ir.Type) -> None:
    collection, index, slot = function.args
    entry, bounds, access = (function.append_basic_block(name) for name in ("entry", "bounds", "access"))
    builder = ir.IRBuilder(entry)
    invalid = function.append_basic_block("invalid")
    missing = builder.or_(_is_null(builder, collection), _is_null(builder, slot))
    builder.cbranch(missing, invalid, bounds)

    builder.position_at_end(bounds)
    length = builder.load(_field(builder, collection, owner, "length"), name="length")
    accepted = builder.icmp_unsigned("<", index, length, name="in_bounds")
    # Array writes check bounds before mutability in C. List writes report a refused mutation even out of bounds.
    if operation == "set" and owner == "array":
        mutable = function.append_basic_block("mutable")
        builder.cbranch(accepted, mutable, invalid)
        builder.position_at_end(mutable)
        accepted = ir.IntType(1)(1)
    if operation == "set":
        for name in ("frozen", "held"):
            state = builder.load(_field(builder, collection, owner, name), name=name)
            accepted = builder.and_(accepted, builder.icmp_unsigned("==", state, state.type(0)))
    refused = function.append_basic_block("refused") if operation == "set" else invalid
    builder.cbranch(accepted, access, refused)

    builder.position_at_end(invalid)
    builder.ret(_FLAG(0))

    if operation == "set":
        builder.position_at_end(refused)
        runtime = _declared(function.module, f"sigil_{owner}_set", _FLAG, function.function_type.args)
        builder.ret(builder.call(runtime, function.args))

    builder.position_at_end(access)
    data = builder.load(_field(builder, collection, owner, "data"), name="data")
    stored = builder.gep(builder.bitcast(data, layout.as_pointer()), (index,), inbounds=True, name="stored")
    slot = builder.bitcast(slot, layout.as_pointer())
    if operation == "get":
        builder.store(builder.load(stored, name="element"), slot)
    else:
        value = builder.load(slot, name="value")
        previous = builder.load(stored, name="previous")
        builder.store(value, stored)
        # Like `equals` of the element type: -0.0 is 0.0, and NaN is always another value.
        if isinstance(layout, (ir.FloatType, ir.DoubleType)):
            changed = builder.fcmp_unordered("!=", previous, value, name="changed")
        else:
            changed = builder.icmp_unsigned("!=", previous, value, name="changed")
        version = _field(builder, collection, owner, "mutation_version")
        builder.store(builder.add(builder.load(version), builder.zext(changed, _LENGTH)), version)
    builder.ret(_FLAG(1))


def _is_null(builder: ir.IRBuilder, collection: ir.Value) -> ir.Value:
    return builder.icmp_unsigned("==", collection, ir.Constant(_POINTER, None), name="is_null")


def _field(builder: ir.IRBuilder, collection: ir.Value, owner: str, name: str) -> ir.Value:
    header = builder.bitcast(collection, HEADERS[owner].as_pointer())
    return builder.gep(header, (_FIELD(0), _FIELD(FIELDS[owner][name])), inbounds=True)


def _declared(module: ir.Module, name: str, returns: ir.Type, parameters: tuple[ir.Type, ...]) -> ir.Function:
    return module.globals.get(name) or ir.Function(module, ir.FunctionType(returns, parameters), name=name)


def _new_inline_function(module: ir.Module, name: str, kind: ir.FunctionType) -> ir.Function:
    function = ir.Function(module, kind, name=name)
    function.linkage = "internal"
    function.attributes.add("alwaysinline")
    return function
