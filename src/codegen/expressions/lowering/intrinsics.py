"""Lower native standard functions and their Sigil callable entry points."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.symbols import FunctionSymbol
from src.analyzer.types import CollectionType, OptionType, ResultType, SemanticType, TaskType


def _returned_list(returns: SemanticType) -> CollectionType | None:
    """The list that a native returns, directly or as the success of the Task it creates."""
    if isinstance(returns, TaskType) and isinstance(returns.result, ResultType):
        returns = returns.result.success
        if isinstance(returns, OptionType):
            returns = returns.inner
    return returns if isinstance(returns, CollectionType) else None


def emit_native_intrinsic(
    codegen: Any, builder: ir.IRBuilder, symbol: FunctionSymbol, arguments: list[ir.Value]
) -> ir.Value:
    """Call the LLVM intrinsic of a native function, or its C function when the name has no ``llvm.`` prefix.

    A C function that returns a list takes the type-ops descriptor of its elements as an extra last argument.
    """
    name, returns = symbol.native_intrinsic, symbol.signature.returns
    assert name is not None
    if name.startswith("llvm."):
        return builder.call(builder.module.declare_intrinsic(name, [arguments[0].type]), arguments)
    returned_list = _returned_list(returns)
    if returned_list is not None:
        descriptor = codegen._type_ops_descriptor(returned_list.element)
        arguments = [*arguments, builder.bitcast(descriptor, ir.IntType(8).as_pointer())]
    module = builder.module
    function = module.globals.get(name)
    if function is None:
        function_type = ir.FunctionType(codegen._llvm_type(returns), [argument.type for argument in arguments])
        function = ir.Function(module, function_type, name=name)
    return builder.call(function, arguments)


def emit_native_function(codegen: Any, symbol: FunctionSymbol) -> None:
    assert symbol.codegen_name is not None and symbol.native_intrinsic is not None
    function = ir.Function(codegen.module, codegen._callable_function_type(symbol.signature), name=symbol.codegen_name)
    builder = ir.IRBuilder(function.append_basic_block("entry"))
    builder.ret(emit_native_intrinsic(codegen, builder, symbol, list(function.args[1:])))
