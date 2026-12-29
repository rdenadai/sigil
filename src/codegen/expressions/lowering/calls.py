"""Lower identifiers, named calls, and pipe expressions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.core_methods import NEW_FROM_FIELDS
from src.analyzer.symbols import FunctionSymbol, Symbol, VariableSymbol
from src.codegen.expressions.lifetimes import REPLACED_CALLEE, keep_value, mark_replaced_reads
from src.codegen.expressions.lowering.intrinsics import emit_native_intrinsic
from src.codegen.matrix import emit_matrix_native
from src.analyzer.types import NONE, FunctionType, ResultType
from src.parser.schema import ASTNode, ASTType

if TYPE_CHECKING:
    from src.codegen.expressions.core import CoreCodegenMixin


def emit_pipe(codegen: CoreCodegenMixin, node: ASTNode, expected_type: object | None) -> ir.Value:
    left, rhs = node.children
    member_call = node.metadata.get("pipe_member_call")
    if member_call is not None:
        value = codegen._emit_expression(member_call, expected_type)
        if member_call.metadata.get("owned_typeops_result"):
            node.metadata["owned_typeops_result"] = True
        else:
            node.metadata.pop("owned_typeops_result", None)
        return value
    if rhs.type not in {ASTType.IDENTIFIER, ASTType.CALL_EXPRESSION}:
        lowered = codegen._replace_pipe_placeholder(rhs, left)
        codegen._synthetic_node_types[codegen._keep_synthetic_node(lowered)] = codegen._node_semantic_type(node)  # type: ignore[attr-defined]
        mark_replaced_reads([lowered], codegen._analysis)
        value = codegen._emit_expression(lowered, expected_type)
        if lowered.metadata.get("owned_typeops_result"):
            node.metadata["owned_typeops_result"] = True
        else:
            node.metadata.pop("owned_typeops_result", None)
        return value
    if rhs.type == ASTType.IDENTIFIER:
        lowered = ASTNode(type=ASTType.CALL_EXPRESSION, value=rhs.value, children=[left], token=node.token)
    else:
        lowered = ASTNode(
            type=ASTType.CALL_EXPRESSION,
            value=rhs.value,
            children=[left, *rhs.children],
            token=node.token,
        )
    lowered.metadata.update(node.metadata)
    codegen._synthetic_node_types[codegen._keep_synthetic_node(lowered)] = codegen._analysis["node_types"].get(id(node))  # type: ignore[attr-defined]
    mark_replaced_reads([lowered], codegen._analysis)
    value = codegen._emit_expression(lowered, expected_type)
    if lowered.metadata.get("owned_typeops_result"):
        node.metadata["owned_typeops_result"] = True
    else:
        node.metadata.pop("owned_typeops_result", None)
    return value


def _module_global_slot(codegen: CoreCodegenMixin, symbol: Symbol, name: str) -> ir.GlobalVariable:
    slot = codegen.module.globals.get(name)
    if not isinstance(slot, ir.GlobalVariable):
        llvm_type = codegen._result_payload_llvm_type(symbol.type)  # type: ignore[attr-defined]
        slot = ir.GlobalVariable(codegen.module, llvm_type, name=name)
    return slot


def emit_identifier(codegen: CoreCodegenMixin, node: ASTNode, semantic_type: object) -> ir.Value:
    if (closure := codegen._generic_local_closure(node)) is not None:  # type: ignore[attr-defined]
        return closure
    symbol = node.metadata.get("resolved_symbol") or codegen._analysis["symbols"].get(str(node.value))
    codegen_name = node.metadata.get("codegen_name") or getattr(symbol, "codegen_name", None)
    source_binding = (
        codegen_name is not None
        and getattr(symbol, "codegen_name", None) == codegen_name
        and not node.metadata.get("local_function")
    ) or bool(node.metadata.get("numeric_literal_source_binding"))
    slot = codegen._locals.get(str(node.value))
    if slot is not None and (
        not source_binding or slot is getattr(codegen, "_junction_branch_view_slots", {}).get(str(node.value))
    ):
        return codegen._builder.load(slot, name=str(node.value))
    if not source_binding:
        capture = codegen._active_captures.get(str(node.value))
        if capture is not None:
            environment, _, index = capture
            field_pointer = codegen._builder.gep(
                environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
            )
            return codegen._builder.load(field_pointer, name=str(node.value))
        recursive = getattr(codegen, "_recursive_functions", {}).get(str(node.value))
        if recursive is not None:
            function, environment, signature = recursive
            value = codegen._builder.insert_value(
                ir.Constant(codegen._callable_value_type(signature), None), function, 0, name="recursive_function"
            )
            return codegen._builder.insert_value(value, environment, 1, name="recursive_closure")
    if codegen_name and (
        isinstance(symbol, VariableSymbol) or not isinstance(getattr(symbol, "type", None), FunctionType)
    ):
        constant_integer = getattr(symbol, "compile_time_integer", None)
        if constant_integer is not None and not getattr(symbol, "is_mutable", True):
            return ir.Constant(codegen._llvm_type(symbol.type), constant_integer)
        global_value = _module_global_slot(codegen, symbol, codegen_name)
        return codegen._builder.load(global_value, name=str(node.value))
    function_name = codegen_name or str(node.value)
    if node.metadata.get("local_function") and node.metadata.get("function_declaration_id") is not None:
        function_name = f"{function_name}.local.{node.metadata['function_declaration_id']}"
    resolved_type_arguments = node.metadata.get("resolved_type_arguments")
    if resolved_type_arguments:
        resolved_type_arguments = tuple(
            codegen._substitute_type(argument, codegen._type_substitutions)  # type: ignore[attr-defined]
            for argument in resolved_type_arguments
        )
        function_name = codegen._specialized_function_name(function_name, resolved_type_arguments)
    function = codegen.module.globals.get(function_name)
    if (
        not isinstance(function, ir.Function)
        and (node.metadata.get("codegen_name") or getattr(symbol, "codegen_name", None))
        and isinstance(getattr(symbol, "type", None), FunctionType)
    ):
        signature = codegen._substitute_type(
            node.metadata.get("specialized_signature", symbol.type), codegen._type_substitutions
        )
        function = ir.Function(codegen.module, codegen._callable_function_type(signature), name=function_name)
    if isinstance(function, ir.Function):
        signature = semantic_type
        if not isinstance(signature, FunctionType):
            raise codegen._error(f"Function '{node.value}' is missing a signature")
        callable_type = codegen._callable_value_type(signature)
        value = codegen._builder.insert_value(ir.Constant(callable_type, None), function, 0, name="callable_function")
        return codegen._builder.insert_value(value, codegen._null_environment(), 1, name="callable")
    raise codegen._error(f"Cannot lower unresolved identifier '{node.value}'")


def _keep_callee(codegen: CoreCodegenMixin, call: ASTNode) -> ir.Value | None:
    """Read the closure that a call names before its arguments, and keep it until the call ends."""
    if str(call.value) in codegen._default_values:  # type: ignore[attr-defined]
        return None
    signature = getattr(call.metadata.get("resolved_symbol"), "type", None)
    return keep_value(codegen, emit_identifier(codegen, call, signature), signature)


def emit_named_call(
    codegen: CoreCodegenMixin, node: ASTNode, expected_type: object | None, semantic_type: object, llvm_type: ir.Type
) -> ir.Value:
    if node.value == "super":
        return codegen._emit_super_constructor_call(node)
    if node.value == NEW_FROM_FIELDS:
        return codegen._emit_new_from_fields(node)  # type: ignore[attr-defined]
    if "c_pointer_constructor" in node.metadata:
        return codegen._emit_c_pointer_constructor(node)  # type: ignore[attr-defined]
    spread_arguments = node.metadata.get("builtin_spread_arguments")
    if (
        spread_arguments is not None
        and node.value in {"len", "abs", "iter", "next", "to_list", "Ok", "Err"}
        and codegen._is_builtin_call(node.value, node)
    ):
        argument_type = codegen._node_semantic_type(spread_arguments[0])
        values, temporaries = codegen._emit_call_arguments(  # type: ignore[attr-defined]
            node.children, spread_arguments, argument_types=(argument_type,), source_indices=[0]
        )
        argument = ASTNode(type=ASTType.IDENTIFIER, value="$unary_spread_value", token=node.token)
        transfer_payload = (
            node.value in {"Ok", "Err"}
            and codegen._type_ops_contains_complex(argument_type)  # type: ignore[attr-defined]
            and any(value is values[0] for value, _ in temporaries)
        )
        if transfer_payload:
            argument.metadata["owned_typeops_result"] = True
        call = ASTNode(type=node.type, value=node.value, children=[argument], token=node.token)
        call.metadata["is_builtin_call"] = True
        codegen._analysis["node_types"][codegen._keep_synthetic_node(argument)] = argument_type  # type: ignore[attr-defined]
        codegen._analysis["node_types"][codegen._keep_synthetic_node(call)] = semantic_type  # type: ignore[attr-defined]
        previous_defaults = codegen._default_values
        codegen._default_values = {**previous_defaults, str(argument.value): values[0]}
        try:
            result = codegen._emit_expression(call, expected_type)
        finally:
            codegen._default_values = previous_defaults
            codegen._analysis["node_types"].pop(id(argument), None)  # type: ignore[attr-defined]
            codegen._analysis["node_types"].pop(id(call), None)  # type: ignore[attr-defined]
        if call.metadata.get("owned_typeops_result"):
            node.metadata["owned_typeops_result"] = True
        if transfer_payload:
            temporaries = [(value, kind) for value, kind in temporaries if value is not values[0]]
        codegen._release_call_temporaries(temporaries)  # type: ignore[attr-defined]
        return result
    if node.value in {"Ok", "Err"} and codegen._is_builtin_call(node.value, node):
        if not isinstance(semantic_type, ResultType):
            raise codegen._error(f"{node.value} requires a concrete Result type")
        is_ok = node.value == "Ok"
        payload_type = semantic_type.success if is_ok else semantic_type.error
        if payload_type == NONE:
            # The value has no content, but what gives it can do work or fail.
            codegen._emit_expression(node.children[0], payload_type)
            payload = ir.Constant(ir.IntType(8), 0)
        else:
            payload = codegen._emit_expression(node.children[0], payload_type)
            tracked_payload = payload
            payload = codegen._coerce_option_payload(
                payload,
                payload_type,
                node=node.children[0],
                source_type=codegen._analysis["node_types"].get(id(node.children[0])),
            )
        if codegen._junction_expression_is_borrowed(node.children[0]):  # type: ignore[attr-defined]
            codegen._retain_managed(payload, payload_type)
        value = ir.Constant(llvm_type, None)
        value = codegen._builder.insert_value(value, ir.Constant(ir.IntType(8), 1 if is_ok else 0), 0)
        result = codegen._builder.insert_value(value, payload, 1 if is_ok else 2)
        pending_owners = getattr(codegen, "_pending_tuple_owners", {})
        nested_owners = pending_owners.pop(id(node.children[0]), [])
        if payload_type != NONE and node.children[0].metadata.get("owned_typeops_result"):
            codegen._forget_expression_temporary(tracked_payload)  # type: ignore[attr-defined]
            codegen._track_expression_temporary(result, semantic_type)  # type: ignore[attr-defined]
            node.metadata["owned_typeops_result"] = True
        else:
            node.metadata.pop("owned_typeops_result", None)
            if nested_owners:
                pending_owners[id(node)] = nested_owners
        return result
    if "assert_comparison" in node.metadata:
        return codegen._emit_assert_comparison(node)  # type: ignore[attr-defined]
    if "assert_pattern" in node.metadata:
        return codegen._emit_assert_matches(node)  # type: ignore[attr-defined]
    if node.value == "print" and codegen._is_builtin_call(node.value, node):
        return codegen._emit_builtin_print(node)
    if node.value == "input" and codegen._is_builtin_call(node.value, node):
        if "builtin_spread_arguments" in node.metadata:
            for argument in node.children:
                codegen._emit_expression(argument.children[0])
        return codegen._emit_builtin_input()
    if node.value == "range" and codegen._is_builtin_call(node.value, node):
        return codegen._emit_builtin_range(node)
    if node.value == "iter" and codegen._is_builtin_call(node.value, node):
        return codegen._emit_builtin_iter(node)
    if node.value == "next" and codegen._is_builtin_call(node.value, node):
        return codegen._emit_builtin_next(node)
    if node.value == "take" and codegen._is_builtin_call(node.value, node):
        return codegen._emit_builtin_adapter(node, skip=False)
    if node.value == "skip" and codegen._is_builtin_call(node.value, node):
        return codegen._emit_builtin_adapter(node, skip=True)
    if node.value == "transform" and codegen._is_builtin_call(node.value, node):
        return codegen._emit_callback_adapter(node, filter_values=False)
    if node.value == "filter" and codegen._is_builtin_call(node.value, node):
        return codegen._emit_callback_adapter(node, filter_values=True)
    if node.value == "to_list" and codegen._is_builtin_call(node.value, node):
        return codegen._emit_builtin_to_list(node)
    if node.value == "reduce" and codegen._is_builtin_call(node.value, node):
        return codegen._emit_builtin_reduce(node)
    if node.value == "each" and codegen._is_builtin_call(node.value, node):
        return codegen._emit_builtin_each(node)
    if node.value == "len" and codegen._is_builtin_call(node.value, node):
        return codegen._emit_builtin_len(node, llvm_type)
    if node.value == "abs" and codegen._is_builtin_call(node.value, node):
        return codegen._emit_builtin_abs(node)
    if node.value == "min" and codegen._is_builtin_call(node.value, node):
        return codegen._emit_builtin_minmax(node, take_min=True)
    if node.value == "max" and codegen._is_builtin_call(node.value, node):
        return codegen._emit_builtin_minmax(node, take_min=False)
    constructor_name = node.metadata.get("codegen_name", str(node.value))
    resolved_type_arguments = node.metadata.get("resolved_type_arguments")
    if resolved_type_arguments:
        class_arguments = tuple(
            codegen._substitute_type(argument, codegen._type_substitutions)  # type: ignore[attr-defined]
            for argument in resolved_type_arguments
        )
        constructor_name = codegen._specialized_class_name(constructor_name, class_arguments)
    if constructor_name in codegen._class_types:
        constructor = codegen.module.globals.get(f"{constructor_name}.new")
        if isinstance(constructor, ir.Function):
            arguments, temporaries = codegen._emit_call_arguments(
                node.children,
                node.metadata.get("bound_arguments"),
                node.metadata.get("bound_argument_names"),
                node.metadata.get("bound_argument_defaults"),
                argument_types=node.metadata.get("bound_argument_types"),
                source_indices=node.metadata.get("bound_argument_source_indices"),
                default_type_substitutions=node.metadata.get("default_type_substitutions"),
                call=node,
            )
            result = codegen._builder.call(constructor, arguments, name="constructor_call")
            codegen._release_call_temporaries(temporaries)
            if (
                result.type != llvm_type
                and isinstance(result.type, ir.PointerType)
                and isinstance(llvm_type, ir.PointerType)
            ):
                result = codegen._builder.bitcast(result, llvm_type, name="base_constructor_result")
            return result
        if node.children:
            _, temporaries = codegen._emit_call_arguments(
                node.children,
                node.metadata.get("bound_arguments"),
                argument_types=node.metadata.get("bound_argument_types"),
                source_indices=node.metadata.get("bound_argument_source_indices"),
                default_type_substitutions=node.metadata.get("default_type_substitutions"),
                call=node,
            )
            codegen._release_call_temporaries(temporaries)
        result = codegen._emit_empty_class_instance(constructor_name, codegen._llvm_type(semantic_type))
        if (
            result.type != llvm_type
            and isinstance(result.type, ir.PointerType)
            and isinstance(llvm_type, ir.PointerType)
        ):
            result = codegen._builder.bitcast(result, llvm_type, name="base_constructor_result")
        return result
    function_name = node.metadata.get("codegen_name", str(node.value))
    if node.metadata.get("local_function") and node.metadata.get("function_declaration_id") is not None:
        function_name = f"{function_name}.local.{node.metadata['function_declaration_id']}"
    resolved_type_arguments = node.metadata.get("resolved_type_arguments")
    if resolved_type_arguments:
        resolved_type_arguments = tuple(
            codegen._substitute_type(argument, codegen._type_substitutions)  # type: ignore[attr-defined]
            for argument in resolved_type_arguments
        )
        function_name = codegen._specialized_function_name(function_name, resolved_type_arguments)
    function = codegen.module.globals.get(function_name)
    symbol = node.metadata.get("resolved_symbol") or codegen._analysis["symbols"].get(str(node.value))
    native_intrinsic = (
        symbol.native_intrinsic
        if isinstance(symbol, FunctionSymbol) and node.metadata.get("codegen_name") == symbol.codegen_name
        else None
    )
    if (
        native_intrinsic is None
        and not isinstance(function, ir.Function)
        and node.metadata.get("codegen_name")
        and isinstance(getattr(symbol, "type", None), FunctionType)
    ):
        signature = codegen._substitute_type(
            node.metadata.get("specialized_signature", symbol.type), codegen._type_substitutions
        )
        function = ir.Function(codegen.module, codegen._callable_function_type(signature), name=function_name)
    if native_intrinsic is not None and native_intrinsic.endswith("_held_once"):
        # These read a reference count, so nothing may take a reference to their argument, as a call does.
        operands = [codegen._emit_expression(child) for child in node.children]
        operands[0] = codegen._void_pointer(operands[0])  # type: ignore[attr-defined]
        return emit_native_intrinsic(codegen, codegen._builder, symbol, operands)
    closure = _keep_callee(codegen, node) if REPLACED_CALLEE in node.metadata else None
    arguments, temporaries = codegen._emit_call_arguments(
        node.children,
        node.metadata.get("bound_arguments"),
        node.metadata.get("bound_argument_names"),
        node.metadata.get("bound_argument_defaults"),
        argument_types=node.metadata.get("bound_argument_types"),
        source_indices=node.metadata.get("bound_argument_source_indices"),
        default_type_substitutions=node.metadata.get("default_type_substitutions"),
        call=node,
    )
    if str(node.value) in codegen._default_values and isinstance(
        codegen._default_types.get(str(node.value)),  # type: ignore[attr-defined]
        FunctionType,
    ):
        closure = codegen._default_values[str(node.value)]
        function_pointer = codegen._builder.extract_value(closure, 0, name="closure_function")  # type: ignore[attr-defined]
        environment = codegen._builder.extract_value(closure, 1, name="closure_environment")  # type: ignore[attr-defined]
        result = codegen._builder.call(function_pointer, [environment, *arguments], name="closure_call")  # type: ignore[attr-defined]
        codegen._release_call_temporaries(temporaries)  # type: ignore[attr-defined]
        return codegen._mark_owned_typeops_result(node, result)  # type: ignore[attr-defined]
    if closure is None:
        closure = codegen._generic_local_closure(node)  # type: ignore[attr-defined]
    if closure is not None:
        function_pointer = codegen._builder.extract_value(closure, 0, name="closure_function")
        environment = codegen._builder.extract_value(closure, 1, name="closure_environment")
        result = codegen._builder.call(function_pointer, [environment, *arguments], name="closure_call")
        codegen._release_call_temporaries(temporaries)
        return codegen._mark_owned_typeops_result(node, result)
    recursive = getattr(codegen, "_recursive_functions", {}).get(str(node.value))
    if recursive is not None:
        function, environment, _ = recursive
        result = codegen._builder.call(function, [environment, *arguments], name="recursive_call")
        codegen._release_call_temporaries(temporaries)
        return codegen._mark_owned_typeops_result(node, result)
    if (
        isinstance(symbol, FunctionSymbol)
        and not node.metadata.get("local_function")
        and (native_intrinsic is not None or isinstance(function, ir.Function))
    ):
        builder = codegen._builder
        if native_intrinsic is not None and native_intrinsic.startswith("sigil_worker_"):
            types = resolved_type_arguments or ()
            result = codegen._emit_worker_native(symbol, arguments, temporaries, types)  # type: ignore[attr-defined]
            return codegen._mark_owned_typeops_result(node, result)  # type: ignore[attr-defined]
        if native_intrinsic is not None:
            if native_intrinsic.startswith("sigil_matrix_"):
                result = emit_matrix_native(codegen, symbol, arguments, resolved_type_arguments or ())
            else:
                type_argument = resolved_type_arguments[0] if resolved_type_arguments else None
                result = emit_native_intrinsic(codegen, builder, symbol, arguments, type_argument)
        elif symbol.c_function is not None and symbol.c_function.variadic:
            result = codegen._emit_c_call(symbol, arguments, node.metadata["bound_argument_types"])  # type: ignore[attr-defined]
        else:
            codegen._mark_matrix_call(function_name)  # type: ignore[attr-defined]
            result = builder.call(function, [codegen._null_environment(), *arguments], name="call")
            # Keep source identity through wrapper redirects. This Python attribute is never serialized.
            result.sigil_call_site = id(node)
            result = codegen._decided_result(node, result)  # type: ignore[attr-defined]
        codegen._release_call_temporaries(temporaries)
        return codegen._mark_owned_typeops_result(node, result)
    if isinstance(symbol, VariableSymbol) and symbol.codegen_name is not None:
        slot = _module_global_slot(codegen, symbol, symbol.codegen_name)
    else:
        slot = codegen._locals.get(str(node.value))
    if slot is not None:
        closure = codegen._builder.load(slot, name="closure")
        function_pointer = codegen._builder.extract_value(closure, 0, name="closure_function")
        environment = codegen._builder.extract_value(closure, 1, name="closure_environment")
        result = codegen._builder.call(function_pointer, [environment, *arguments], name="closure_call")
        codegen._release_call_temporaries(temporaries)
        return codegen._mark_owned_typeops_result(node, result)
    if isinstance(function, ir.Function):
        result = codegen._builder.call(function, [codegen._null_environment(), *arguments], name="call")
        codegen._release_call_temporaries(temporaries)
        return codegen._mark_owned_typeops_result(node, result)
    capture = codegen._active_captures.get(str(node.value))
    if capture is not None:
        environment, _, index = capture
        field_pointer = codegen._builder.gep(
            environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
        )
        closure = codegen._builder.load(field_pointer, name="closure")
        function_pointer = codegen._builder.extract_value(closure, 0, name="closure_function")
        environment = codegen._builder.extract_value(closure, 1, name="closure_environment")
        result = codegen._builder.call(function_pointer, [environment, *arguments], name="closure_call")
        codegen._release_call_temporaries(temporaries)
        return codegen._mark_owned_typeops_result(node, result)
    raise codegen._error(f"Cannot lower unresolved function '{node.value}'")
