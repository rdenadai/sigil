"""Calls of the C functions behind `std.matrix`."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.matrix.elements import split_nested
from src.analyzer.standard import MATRIX_ERROR
from src.analyzer.symbols import FunctionSymbol
from src.analyzer.types import ArrayType, MatrixType, ResultType, SemanticType
from src.codegen.matrix.layout import FLAG, INDEX, POINTER, call_runtime, dtype_code


def emit_matrix_native(
    codegen: Any, symbol: FunctionSymbol, arguments: list[ir.Value], type_arguments: tuple[SemanticType, ...]
) -> ir.Value:
    """Call a native of `std.matrix` with the numbers of its element types in place of the type arguments."""
    name = str(symbol.native_intrinsic)
    element = type_arguments[0]
    builder = codegen._builder
    if name == "sigil_matrix_fill":
        value = codegen._void_pointer(codegen._store_member_operand(arguments[-1], element, "matrix_value"))
        arguments = [*arguments[:-1], value]
    if name in {"sigil_matrix_combine", "sigil_matrix_product"}:
        slot = codegen._entry_alloca(codegen._llvm_type(ResultType(MatrixType(element), MATRIX_ERROR)), "matrix_result")
        operands = (*arguments, builder.bitcast(slot, POINTER))
        call_runtime(codegen.module, builder, name, ir.VoidType(), operands)
        return builder.load(slot)
    if name in {"sigil_matrix_pair", "sigil_matrix_where", "sigil_matrix_test"}:
        if name == "sigil_matrix_test":
            arguments = [arguments[0], builder.zext(arguments[1], FLAG), arguments[2]]
        return call_runtime(codegen.module, builder, name, POINTER, arguments)
    if name not in {"sigil_matrix_nest", "sigil_matrix_flat"}:
        return call_runtime(codegen.module, builder, name, POINTER, (*arguments, dtype_code(element)))
    levels, leaf = split_nested(type_arguments[1])
    arrays = sum(1 << index for index, level in enumerate(levels) if isinstance(level, ArrayType))
    signature = codegen._substitute_type(symbol.signature, dict(zip(symbol.type_parameters, type_arguments)))
    slot = codegen._entry_alloca(codegen._llvm_type(signature.returns), "matrix_result")
    result = builder.bitcast(slot, POINTER)
    operands = (*arguments, dtype_code(element), dtype_code(leaf), INDEX(len(levels)), INDEX(arrays), result)
    call_runtime(codegen.module, builder, name, ir.VoidType(), operands)
    return builder.load(slot)
