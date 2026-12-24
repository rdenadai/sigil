"""The storage of a matrix as compiled code reads it, and its calls into src/runtime/matrix/."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import BYTE, MATRIX_ELEMENTS, SemanticType

POINTER = ir.IntType(8).as_pointer()
FLAG = ir.IntType(8)
INDEX = ir.IntType(64)
KIND = ir.IntType(32)

# The fields of `sigil_matrix` in src/runtime/matrix/matrix.h; the shape follows them and has one int64 for each axis.
HEADER = ir.LiteralStructType([INDEX, INDEX, INDEX, FLAG, FLAG, POINTER, ir.ArrayType(INDEX, 0)])
RANK, SIZE, FROZEN, DATA, SHAPE = 1, 2, 4, 5, 6


def dtype_code(element: SemanticType) -> ir.Constant:
    """Return the `sigil_matrix_dtype` of an element type. A list of bytes can only be the source of a matrix."""
    return ir.Constant(KIND, len(MATRIX_ELEMENTS) if element == BYTE else MATRIX_ELEMENTS.index(element))


def load_field(builder: ir.IRBuilder, matrix: ir.Value, field: int, name: str) -> ir.Value:
    header = builder.bitcast(matrix, HEADER.as_pointer())
    return builder.load(builder.gep(header, (KIND(0), KIND(field)), inbounds=True), name=name)


def load_dimension(builder: ir.IRBuilder, matrix: ir.Value, axis: int) -> ir.Value:
    header = builder.bitcast(matrix, HEADER.as_pointer())
    return builder.load(builder.gep(header, (KIND(0), KIND(SHAPE), KIND(axis)), inbounds=True), name="dimension")


def mark_position(codegen: Any, name: str = "sigil_matrix_at") -> None:
    """Tell the runtime the position of the matrix call that comes next, for the report of a failure."""
    call_runtime(codegen.module, codegen._builder, name, ir.VoidType(), codegen._source_place_arguments())


def call_runtime(
    module: ir.Module, builder: ir.IRBuilder, name: str, returns: ir.Type, arguments: Sequence[ir.Value]
) -> Any:
    function = module.globals.get(name) or ir.Function(
        module, ir.FunctionType(returns, [argument.type for argument in arguments]), name=name
    )
    return builder.call(function, arguments, name="" if isinstance(returns, ir.VoidType) else "matrix")
