"""Choose how to lower an effect handler expression."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llvmlite import ir  # type: ignore[import-untyped]

from src.codegen.expressions.effects.frames import EffectAbort
from src.analyzer.types import FunctionType
from src.parser.schema import ASTNode, ASTType
from src.specialization.nodes import walk_nodes

if TYPE_CHECKING:
    from src.codegen.expressions.core import CoreCodegenMixin


def emit_handle(codegen: CoreCodegenMixin, node: ASTNode, expected_type: object | None) -> ir.Value:
    try:
        computation = node.children[0]
        if computation.type == ASTType.PERFORM_EXPRESSION:
            return codegen._emit_direct_perform_handle(node, expected_type)
        if computation.type in {
            ASTType.CALL_EXPRESSION,
            ASTType.CLASS_MEMBER_ACCESS,
            ASTType.STRING_TEMPLATE,
            ASTType.RECORD_LITERAL,
            ASTType.BINARY_EXPRESSION,
            ASTType.LOGICAL_EXPRESSION,
            ASTType.CHAINED_COMPARISON_EXPRESSION,
            ASTType.LIST_LITERAL,
            ASTType.TUPLE_LITERAL,
            ASTType.ARRAY_LITERAL,
            ASTType.MATRIX_LITERAL,
            ASTType.SET_LITERAL,
            ASTType.MAP_LITERAL,
            ASTType.CAST_EXPRESSION,
            ASTType.UNARY_EXPRESSION,
            ASTType.TERNARY_EXPRESSION,
            ASTType.MATCH_EXPRESSION,
            ASTType.PIPE_EXPRESSION,
        }:
            source = codegen._effect_source(computation)
            if source is not None and id(source) in codegen._decorator_chains:
                runtime = codegen._emit_runtime_effect_handle(node)
                if runtime is not None:
                    return codegen._mark_owned_typeops_result(node, runtime)
                if codegen._analysis["symbols"][source.value.name].type.effects - {"Blocking"}:
                    raise codegen._error("Continuation lowering is required for a decorated effectful function")
                source = None
            if source is not None:
                direct = codegen._emit_direct_callable_handle(node, source, expected_type)
                if direct is not None:
                    return direct
                forwarded = codegen._emit_forwarded_callable_handle(node, source)
                if forwarded is not None:
                    return forwarded
                symbol = codegen._analysis["symbols"][source.value.name]
                name = symbol.codegen_name or source.value.name
                type_arguments = tuple(
                    codegen._substitute_type(argument, codegen._type_substitutions)  # type: ignore[attr-defined]
                    for argument in computation.metadata.get("resolved_type_arguments", ())
                )
                if type_arguments:
                    name = codegen._specialized_function_name(name, type_arguments)
                function = codegen.module.globals.get(name)
                if (
                    isinstance(function, ir.Function)
                    and function.blocks
                    and isinstance(symbol.type, FunctionType)
                    and symbol.type.effects - {"Blocking"}
                    and (
                        bool(type_arguments)
                        or any(argument.type == ASTType.RECORD_LITERAL for argument in computation.children)
                        or codegen._function_cps_forwardable(source)
                        or source.metadata.get("cps_sequence_lowered")
                        or source.metadata.get("cps_normalized")
                        or any(
                            codegen._cps_effectful_call(child) is not None for child in codegen._nodes(source.children)
                        )
                        or any(codegen._cps_clause_forwards_perform(clause) for clause in node.children[1:])
                        or any(
                            statement.type
                            in {
                                ASTType.CONDITIONAL_STATEMENT,
                                ASTType.FOR_STATEMENT,
                                ASTType.LOOP_STATEMENT,
                                ASTType.MATCH_STATEMENT,
                                ASTType.TRY_STATEMENT,
                            }
                            for clause in node.children[1:]
                            for statement in clause.children
                        )
                        or any(
                            statement.type
                            in {
                                ASTType.CONDITIONAL_STATEMENT,
                                ASTType.FOR_STATEMENT,
                                ASTType.LOOP_STATEMENT,
                                ASTType.MATCH_EXPRESSION,
                            }
                            for statement in codegen._nodes(source.children)
                        )
                        or any(
                            statement.type in {ASTType.FOR_STATEMENT, ASTType.LOOP_STATEMENT}
                            for child in source.children
                            if child.type == ASTType.TRY_STATEMENT
                            for statement in codegen._nodes(child.value)
                        )
                    )
                ):
                    runtime = codegen._emit_runtime_effect_handle(node)
                    if runtime is not None:
                        return codegen._mark_owned_typeops_result(node, runtime)
            if source is not None and codegen._function_has_perform(source):
                return codegen._emit_suspended_function_handle(node, source)
            if (
                source is not None
                and id(source) not in codegen._decorator_chains
                and not codegen._function_has_indirect_effect(source)
                and codegen._analysis["symbols"][source.value.name].type.effects - {"Blocking"}
            ):
                return codegen._builder.extract_value(codegen._emit_expression(computation), 1, name="effect_done")
            sources = codegen._local_effect_sources(computation)
            if sources:
                runtime = codegen._emit_runtime_effect_handle(node)
                if runtime is not None:
                    return codegen._mark_owned_typeops_result(node, runtime)
                return codegen._emit_mutable_effect_handle(node, sources)
            runtime = codegen._emit_runtime_effect_handle(node)
            if runtime is not None:
                return codegen._mark_owned_typeops_result(node, runtime)
            pure_method = codegen._emit_pure_method_handle(node)
            if pure_method is not None:
                return pure_method
        if not codegen._handle_computation_is_pure(computation):
            raise codegen._error("Continuation lowering is required for effectful handle expressions")
        return codegen._emit_expression(computation, expected_type)
    except EffectAbort as aborted:
        return aborted.value
    except Exception as error:
        located = codegen._locate_effect_error(error, node)  # type: ignore[attr-defined]
        if located is error:
            raise
        raise located from error


def handled_functions_first(nodes: list[ASTNode]) -> list[ASTNode]:
    """Order declarations so that a function is emitted before the functions that handle a call to it.

    Lowering a `handle` reads the emitted body of the handled function to select the stack-bounded
    dispatch, so a handled function declared later would otherwise take a narrower path.
    """
    functions = {node.value.name: node for node in nodes if node.type == ASTType.FUNCTION_DECLARATION}
    ordered: list[ASTNode] = []
    visited: set[int] = set()

    def visit(node: ASTNode) -> None:
        if id(node) in visited:
            return
        visited.add(id(node))
        if node.type == ASTType.FUNCTION_DECLARATION:
            for nested in walk_nodes(node.children):
                computation = nested.children[0] if nested.type == ASTType.HANDLE_EXPRESSION else None
                if computation is not None and computation.type == ASTType.CALL_EXPRESSION:
                    handled = functions.get(computation.value)
                    if handled is not None:
                        visit(handled)
        ordered.append(node)

    for node in nodes:
        visit(node)
    return ordered
