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


def access_function(
    codegen: Any, owner: str, operation: str, element: SemanticType, length: int | None = None
) -> ir.Function:
    """The function that gets or sets an element by its index, with the arguments and the status of the runtime.

    `owner` is "array", "list" or "set"; the elements of a set always go through the runtime. `length` is the one
    that the type of an array gives, which every value of the type has, so the access does not read it.
    """
    signature = ir.FunctionType(_FLAG, (_POINTER, _LENGTH, _POINTER))
    if owner not in HEADERS or element not in PLAIN_ELEMENTS:
        return _declared(codegen.module, f"sigil_{owner}_{operation}", _FLAG, signature.args)
    name = f".sigil.{owner}.{operation}.{element}" + (f".{length}" if length is not None else "")
    function = codegen.module.globals.get(name)
    if function is None:
        function = _new_inline_function(codegen.module, name, signature)
        layout = codegen._collection_element_llvm_type(element)
        _emit_access(function, owner, operation, layout, length)
    return function


def _place(module: ir.Module, access: ir.Instruction, owner: str, place: str) -> ir.Value:
    """Tell the optimizer which part of an array an instruction reads or writes, as TBAA metadata.

    The fields of a header and the elements are never the same memory, so a loop that writes elements does not have to
    read the header again. All elements have one place, since two element types could follow each other in the same
    memory. A call, and an access without a place, can still change everything. Lists have no places: their loops gain
    less than 5% (see #514).
    """
    if owner != "array":
        return access
    root = module.add_metadata(["sigil array"])
    kind = module.add_metadata([place, root, _LENGTH(0)])
    access.set_metadata("tbaa", module.add_metadata([kind, kind, _LENGTH(0)]))
    return access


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


def _emit_access(function: ir.Function, owner: str, operation: str, layout: ir.Type, fixed: int | None) -> None:
    collection, index, slot = function.args
    module = function.module
    entry, bounds, access = (function.append_basic_block(name) for name in ("entry", "bounds", "access"))
    builder = ir.IRBuilder(entry)
    invalid = function.append_basic_block("invalid")
    missing = builder.or_(_is_null(builder, collection), _is_null(builder, slot))
    builder.cbranch(missing, invalid, bounds)

    builder.position_at_end(bounds)
    length = _load_field(builder, collection, owner, "length") if fixed is None else _LENGTH(fixed)
    accepted = builder.icmp_unsigned("<", index, length, name="in_bounds")
    # Array writes check bounds before mutability in C. List writes report a refused mutation even out of bounds.
    if operation == "set" and owner == "array":
        mutable = function.append_basic_block("mutable")
        builder.cbranch(accepted, mutable, invalid)
        builder.position_at_end(mutable)
        accepted = ir.IntType(1)(1)
    if operation == "set":
        for name in ("frozen", "held"):
            state = _load_field(builder, collection, owner, name)
            accepted = builder.and_(accepted, builder.icmp_unsigned("==", state, state.type(0)))
    refused = function.append_basic_block("refused") if operation == "set" else invalid
    builder.cbranch(accepted, access, refused)

    builder.position_at_end(invalid)
    builder.ret(_FLAG(0))

    if operation == "set":
        builder.position_at_end(refused)
        runtime = _declared(function.module, f"sigil_{owner}_set", _FLAG, function.function_type.args)
        status = builder.call(runtime, function.args)
        # The runtime refuses for the same reason, and reports it. With a constant the optimizer knows that the program
        # ends here, so a loop does not go on after a call that could change the array.
        builder.ret(_FLAG(0) if owner == "array" else status)

    builder.position_at_end(access)
    data = _load_field(builder, collection, owner, "data")
    stored = builder.gep(builder.bitcast(data, layout.as_pointer()), (index,), inbounds=True, name="stored")
    slot = builder.bitcast(slot, layout.as_pointer())
    if operation == "get":
        builder.store(_place(module, builder.load(stored, name="element"), owner, "element"), slot)
    else:
        value = builder.load(slot, name="value")
        previous = _place(module, builder.load(stored, name="previous"), owner, "element")
        _place(module, builder.store(value, stored), owner, "element")
        # Like `equals` of the element type: -0.0 is 0.0, and NaN is always another value.
        if isinstance(layout, (ir.FloatType, ir.DoubleType)):
            changed = builder.fcmp_unordered("!=", previous, value, name="changed")
        else:
            changed = builder.icmp_unsigned("!=", previous, value, name="changed")
        version = _load_field(builder, collection, owner, "mutation_version")
        version = builder.add(version, builder.zext(changed, _LENGTH))
        field = _field(builder, collection, owner, "mutation_version")
        _place(module, builder.store(version, field), owner, "mutation_version")
    builder.ret(_FLAG(1))


def _is_null(builder: ir.IRBuilder, collection: ir.Value) -> ir.Value:
    return builder.icmp_unsigned("==", collection, ir.Constant(_POINTER, None), name="is_null")


# The storage of `sigil_string` in containers_internal.h: the bytes, the byte length, the scalar length, the
# reference count and the storage kind. The program reads the bytes and their length when it walks a text.
# tests/e2e/test_native_element_storage.py compares this layout with the C structure, as it does for HEADERS.
STRING_HEADER = ir.LiteralStructType([_POINTER, _LENGTH, _LENGTH, _LENGTH, _FLAG])
STRING_FIELDS = {"bytes": 0, "byte_length": 1}


def string_field(builder: ir.IRBuilder, text: ir.Value, name: str) -> ir.Value:
    """The address of a field of the storage of a text."""
    header = builder.bitcast(text, STRING_HEADER.as_pointer())
    return builder.gep(header, (_FIELD(0), _FIELD(STRING_FIELDS[name])), inbounds=True)


def _field(builder: ir.IRBuilder, collection: ir.Value, owner: str, name: str) -> ir.Value:
    header = builder.bitcast(collection, HEADERS[owner].as_pointer())
    return builder.gep(header, (_FIELD(0), _FIELD(FIELDS[owner][name])), inbounds=True)


def _load_field(builder: ir.IRBuilder, collection: ir.Value, owner: str, name: str) -> ir.Value:
    return _place(builder.module, builder.load(_field(builder, collection, owner, name), name=name), owner, name)


def _declared(module: ir.Module, name: str, returns: ir.Type, parameters: tuple[ir.Type, ...]) -> ir.Function:
    return module.globals.get(name) or ir.Function(module, ir.FunctionType(returns, parameters), name=name)


def _new_inline_function(module: ir.Module, name: str, kind: ir.FunctionType) -> ir.Function:
    function = ir.Function(module, kind, name=name)
    function.linkage = "internal"
    function.attributes.add("alwaysinline")
    return function
