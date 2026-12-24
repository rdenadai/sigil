"""Lowering of `+`, `-`, `*` and `/` with a matrix."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.matrix.operators import MATRIX_OPERATIONS
from src.analyzer.types import MatrixType, SemanticType
from src.codegen.expressions.comparisons import emit_owned_operands
from src.codegen.matrix.layout import KIND, POINTER, call_runtime, mark_position
from src.parser.schema import ASTNode


class MatrixOperatorCodegenMixin:
    def _emit_matrix_binary(self: Any, node: ASTNode, operator: str) -> ir.Value:
        """Hold a reference to each operand, so the runtime sees whether something else holds it too."""
        values, types, temporaries = emit_owned_operands(self, node)
        result = self._emit_matrix_operation(operator, values, types)
        self._release_expression_temporaries(temporaries)
        return self._mark_owned_typeops_result(node, result)

    def _emit_matrix_operation(self: Any, operator: str, values: list[ir.Value], types: list[SemanticType]) -> ir.Value:
        scalar = ir.Constant(POINTER, None)
        operands = []
        for value, kind in zip(values, types, strict=True):
            if not isinstance(kind, MatrixType):
                slot = self._entry_alloca(value.type, "matrix_scalar")
                self._builder.store(value, slot)
                scalar = self._builder.bitcast(slot, POINTER)
                value = ir.Constant(POINTER, None)
            operands.append(value)
        arguments = (KIND(MATRIX_OPERATIONS.index(operator)), *operands, scalar)
        mark_position(self)
        return call_runtime(self.module, self._builder, "sigil_matrix_operate", POINTER, arguments)

    def _emit_matrix_compound(
        self: Any, operator: str, left: ir.Value, right_node: ASTNode, target: SemanticType, kind: SemanticType
    ) -> ir.Value:
        """Compute `target operator value` as a new matrix. The value can replace the target while it runs."""
        left = self._acquire_value(left, target, track=True)
        right = self._emit_expression(right_node)
        if isinstance(kind, MatrixType):
            right = self._own_expression_result(right_node, right, kind)
            self._track_expression_temporary(right, kind)
        result = self._emit_compound_value(operator, left, right, target, kind)
        if isinstance(kind, MatrixType):
            self._release_expression_temporary(right, kind)
        self._release_expression_temporary(left, target)
        return result
