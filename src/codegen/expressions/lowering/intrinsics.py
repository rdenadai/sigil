"""Lower native standard functions and their Sigil callable entry points."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.symbols import FunctionSymbol

if TYPE_CHECKING:
    from src.codegen.base import CodegenBase


def emit_native_intrinsic(builder: ir.IRBuilder, name: str, arguments: list[ir.Value]) -> ir.Value:
    intrinsic = builder.module.declare_intrinsic(name, [arguments[0].type])
    return builder.call(intrinsic, arguments)


def emit_native_function(codegen: CodegenBase, symbol: FunctionSymbol) -> None:
    assert symbol.codegen_name is not None and symbol.native_intrinsic is not None
    function = ir.Function(codegen.module, codegen._callable_function_type(symbol.signature), name=symbol.codegen_name)
    builder = ir.IRBuilder(function.append_basic_block("entry"))
    builder.ret(emit_native_intrinsic(builder, symbol.native_intrinsic, list(function.args[1:])))
