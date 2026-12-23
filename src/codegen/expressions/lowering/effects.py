"""Choose how to lower an effect handler expression."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import NONE, OptionType
from src.parser.schema import ASTNode

if TYPE_CHECKING:
    from src.codegen.expressions.core import CoreCodegenMixin


def emit_handle(codegen: CoreCodegenMixin, node: ASTNode, expected_type: object | None) -> ir.Value:
    """Run a computation under a handler in a function without effects; the others suspend in stages."""
    computation = node.children[0]
    if codegen._handle_computation_is_pure(computation):
        return codegen._emit_expression(computation, expected_type)
    try:
        value = codegen._emit_handled_value(node)  # type: ignore[attr-defined]
        if value is None:
            raise codegen._error("Continuation lowering is required for effectful handle expressions")
        if isinstance(expected_type, OptionType) and codegen._node_semantic_type(node) == NONE:
            return ir.Constant(codegen._llvm_type(expected_type), None)  # type: ignore[attr-defined]
        return codegen._mark_owned_typeops_result(node, value)
    except Exception as error:
        located = codegen._locate_effect_error(error, node)  # type: ignore[attr-defined]
        if located is error:
            raise
        raise located from error
