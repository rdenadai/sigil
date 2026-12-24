"""Calls of the C functions behind `std.matrix`."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.symbols import FunctionSymbol
from src.analyzer.types import CollectionType, SemanticType
from src.codegen.matrix.layout import INDEX, POINTER, call_runtime, dtype_code


def emit_matrix_native(
    codegen: Any, symbol: FunctionSymbol, arguments: list[ir.Value], type_arguments: tuple[SemanticType, ...]
) -> ir.Value:
    """Call a native of `std.matrix` with the numbers of its element types in place of the type arguments."""
    name = symbol.native_intrinsic
    element = type_arguments[0]
    builder = codegen._builder
    if name == "sigil_matrix_fill":
        value = codegen._void_pointer(codegen._store_member_operand(arguments[-1], element, "matrix_value"))
        arguments = [*arguments[:-1], value]
    if name != "sigil_matrix_nest":
        return call_runtime(codegen.module, builder, name, POINTER, (*arguments, dtype_code(element)))
    depth, leaf = 0, type_arguments[1]
    while isinstance(leaf, CollectionType):
        depth, leaf = depth + 1, leaf.element
    signature = codegen._substitute_type(symbol.signature, dict(zip(symbol.type_parameters, type_arguments)))
    slot = codegen._entry_alloca(codegen._llvm_type(signature.returns), "matrix_result")
    operands = (*arguments, dtype_code(element), dtype_code(leaf), INDEX(depth), slot)
    call_runtime(codegen.module, builder, name, ir.VoidType(), operands)
    return builder.load(slot)
