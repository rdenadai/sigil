"""Lower native standard functions and their Sigil callable entry points."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.symbols import FunctionSymbol
from src.analyzer.types import (
    NONE,
    ORDERED_TYPES,
    CollectionType,
    IteratorType,
    MapType,
    OptionType,
    ResultType,
    SemanticType,
    TaskType,
    TypeParameterType,
)


def _returned_elements(returns: SemanticType) -> tuple[SemanticType, ...]:
    """The element types of the list, iterator or map that a native returns, directly, as the success of a Result,
    or inside the Task it creates."""
    if isinstance(returns, TaskType):
        returns = returns.result
    if isinstance(returns, ResultType):
        returns = returns.success
        if isinstance(returns, OptionType):
            returns = returns.inner
    if isinstance(returns, MapType):
        return (returns.key, returns.value)
    return (returns.element,) if isinstance(returns, (CollectionType, IteratorType)) else ()


def emit_native_intrinsic(
    codegen: Any,
    builder: ir.IRBuilder,
    symbol: FunctionSymbol,
    arguments: list[ir.Value],
    type_argument: SemanticType | None = None,
) -> ir.Value:
    """Call the LLVM intrinsic of a native function, or its C function when the name has no ``llvm.`` prefix.

    A C function that returns a list or an iterator takes the type-ops descriptor of its elements as an extra last argument;
    one that returns a map takes those of its keys and of its values.
    One that returns a Result or an Option directly writes it through a pointer, after the other arguments: C has no
    type for the `i1` tag of an Option.
    A native with a parameter of a type parameter takes only values of that type. Its C function takes the type-ops descriptor of
    the type argument, and then the address of each value.
    """
    name, returns = symbol.native_intrinsic, symbol.signature.returns
    assert name is not None
    if name.startswith("llvm."):
        return builder.call(builder.module.declare_intrinsic(name, [arguments[0].type]), arguments)
    if name == "sigil_value_clone":
        return codegen._emit_provided_clone(arguments[0], type_argument, provided=True)
    if name == "sigil_can_heapify":
        # Only built-in scalar orders are guaranteed to run without calling user code.
        return ir.Constant(ir.IntType(1), int(type_argument in ORDERED_TYPES))
    if name == "sigil_enum_variant_at":
        return codegen._emit_variant_at(builder, type_argument, arguments[0])
    if name == "sigil_weak_cell_of":
        arguments = [codegen._void_pointer(arguments[0])]
        type_argument = None
    if name == "sigil_weak_object":
        assert type_argument is not None
        return _emit_weak_object(codegen, builder, arguments[0], type_argument)
    if type_argument is not None and any(isinstance(kind, TypeParameterType) for kind in symbol.signature.parameters):
        values = [codegen._store_member_operand(argument, type_argument, "native_value") for argument in arguments]
        arguments = [codegen._void_pointer(value) for value in (codegen._type_ops_descriptor(type_argument), *values)]
    if name == "sigil_task_run_group":
        fallible = isinstance(type_argument, ResultType)
        arguments = [*arguments, ir.Constant(ir.IntType(8), int(fallible))]
    for element in _returned_elements(returns):
        descriptor = codegen._type_ops_descriptor(element)
        arguments = [*arguments, builder.bitcast(descriptor, ir.IntType(8).as_pointer())]
    return_type = codegen._llvm_type(returns)
    slot = None
    if isinstance(returns, (ResultType, OptionType)):
        with builder.goto_entry_block():
            slot = builder.alloca(return_type, name="native_result")
        arguments = [*arguments, slot]
        return_type = ir.VoidType()
    module = builder.module
    function = module.globals.get(name)
    if function is None:
        function_type = ir.FunctionType(return_type, [argument.type for argument in arguments])
        function = ir.Function(module, function_type, name=name)
    result = builder.call(function, arguments)
    return result if slot is None else builder.load(slot)


def _emit_weak_object(codegen: Any, builder: ir.IRBuilder, cell: ir.Value, kind: SemanticType) -> ir.Value:
    """Return the object of a Weak as an Option, None when it is gone."""
    pointer = ir.IntType(8).as_pointer()
    read = codegen._runtime_function("sigil_weak_object", pointer, pointer)
    found = builder.call(read, (codegen._void_pointer(cell),), name="weak_object")
    option = ir.Constant(codegen._llvm_type(OptionType(kind)), ir.Undefined)
    option = builder.insert_value(option, builder.icmp_unsigned("!=", found, ir.Constant(pointer, None)), 0)
    return builder.insert_value(option, builder.bitcast(found, codegen._llvm_type(kind)), 1)


def emit_native_function(codegen: Any, symbol: FunctionSymbol) -> None:
    assert symbol.codegen_name is not None and symbol.native_intrinsic is not None
    function = ir.Function(codegen.module, codegen._callable_function_type(symbol.signature), name=symbol.codegen_name)
    builder = ir.IRBuilder(function.append_basic_block("entry"))
    result = emit_native_intrinsic(codegen, builder, symbol, list(function.args[1:]))
    if symbol.signature.returns == NONE:
        builder.ret_void()
    else:
        builder.ret(result)
