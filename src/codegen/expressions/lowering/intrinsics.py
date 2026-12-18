"""Lower native standard functions and their Sigil callable entry points."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.symbols import FunctionSymbol


def emit_native_intrinsic(builder: ir.IRBuilder, name: str, arguments: list[ir.Value]) -> ir.Value:
    """Call an LLVM intrinsic, or the C function ``name`` when it has no ``llvm.`` prefix."""
    if name.startswith("llvm."):
        return builder.call(builder.module.declare_intrinsic(name, [arguments[0].type]), arguments)
    module = builder.module
    function = module.globals.get(name)
    if function is None:
        function = ir.Function(module, ir.FunctionType(ir.DoubleType(), [ir.DoubleType()] * len(arguments)), name=name)
    return builder.call(function, arguments)


def emit_native_function(codegen: Any, symbol: FunctionSymbol) -> None:
    assert symbol.codegen_name is not None and symbol.native_intrinsic is not None
    function = ir.Function(codegen.module, codegen._callable_function_type(symbol.signature), name=symbol.codegen_name)
    builder = ir.IRBuilder(function.append_basic_block("entry"))
    builder.ret(emit_native_intrinsic(builder, symbol.native_intrinsic, list(function.args[1:])))
