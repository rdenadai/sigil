"""Expression lowering mixin."""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING, cast

from llvmlite import ir

from src.analyzer.expressions.comparisons import SPECIAL_COMPARISONS
from src.codegen.expressions.comparisons import emit_membership_or_identity
from src.analyzer.symbols import FunctionSymbol
from src.codegen.expressions.effects.frames import EffectAbort
from src.analyzer.types import (
    ArrayType,
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    RecordType,
    MapType,
    OptionType,
    RangeType,
    ResultType,
    STRING,
    TupleType,
    UnionType,
)
from src.analyzer.unary_ternary import signed_integer_literal
from src.lexer.token import TokenKeyword, TokenOperator
from src.parser.schema import ASTNode, ASTType
from src.lexer.scanners import decode_char_literal, decode_integer_literal
from src.codegen.union_typeops import union_member_for_value

if TYPE_CHECKING:
    from src.codegen.codegen import CodeGenerator

_WIDENING_SCALARS = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64}


class CoreCodegenMixin:
    def _is_builtin_call(self, name: object, node: ASTNode | None = None) -> bool:
        if node is not None and "is_builtin_call" in node.metadata:
            return bool(node.metadata["is_builtin_call"])
        symbol = self._analysis["symbols"].get(str(name))
        return symbol is None or bool(getattr(symbol, "is_builtin", False))

    def _node_semantic_type(self, node: ASTNode):
        return self._synthetic_node_types.get(id(node), self._analysis["node_types"].get(id(node)))

    def _widen_scalar(self, node: ASTNode, value: ir.Value, target_type: object | None) -> ir.Value:
        """Widen a number whose own type is narrower than the type that receives it."""
        source_type = self._node_semantic_type(node)
        if source_type is not None and self._type_substitutions:
            source_type = self._substitute_type(source_type, self._type_substitutions)
        if (
            source_type == target_type
            or source_type not in _WIDENING_SCALARS
            or target_type not in {*_WIDENING_SCALARS, COMPLEX}
            or value.type != self._llvm_type(source_type)
        ):
            return value
        return self._coerce_option_payload(value, target_type, source_type=source_type)

    def _emit_expression(self, node: ASTNode, expected_type: object | None = None) -> ir.Value:
        """Emit LLVM for an expression node."""
        if node.type == ASTType.PERFORM_EXPRESSION and node is getattr(self, "_active_effect_node", None):
            return self._active_effect_value
        if node.type == ASTType.PERFORM_EXPRESSION and getattr(self, "_active_effect_handler", None) is not None:
            return self._emit_deep_perform(node, self._active_effect_handler)
        if node.type == ASTType.HANDLE_EXPRESSION:
            try:
                computation = node.children[0]
                if computation.type == ASTType.PERFORM_EXPRESSION:
                    return self._emit_direct_perform_handle(node, expected_type)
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
                    ASTType.SET_LITERAL,
                    ASTType.MAP_LITERAL,
                    ASTType.CAST_EXPRESSION,
                    ASTType.UNARY_EXPRESSION,
                    ASTType.TERNARY_EXPRESSION,
                    ASTType.MATCH_EXPRESSION,
                    ASTType.PIPE_EXPRESSION,
                }:
                    source = self._effect_source(computation)
                    if source is not None and id(source) in self._decorator_chains:
                        runtime = self._emit_runtime_effect_handle(node)
                        if runtime is not None:
                            return self._mark_owned_typeops_result(node, runtime)
                        if self._analysis["symbols"][source.value.name].type.effects - {"Blocking"}:
                            raise self._error("Continuation lowering is required for a decorated effectful function")
                        source = None
                    if source is not None:
                        direct = self._emit_direct_callable_handle(node, source, expected_type)
                        if direct is not None:
                            return direct
                        forwarded = self._emit_forwarded_callable_handle(node, source)
                        if forwarded is not None:
                            return forwarded
                        symbol = self._analysis["symbols"][source.value.name]
                        name = symbol.codegen_name or source.value.name
                        type_arguments = tuple(computation.metadata.get("resolved_type_arguments", ()))
                        if type_arguments:
                            name = self._specialized_function_name(name, type_arguments)
                        function = self.module.globals.get(name)
                        if (
                            isinstance(function, ir.Function)
                            and function.blocks
                            and isinstance(symbol.type, FunctionType)
                            and symbol.type.effects - {"Blocking"}
                            and (
                                bool(type_arguments)
                                or any(argument.type == ASTType.RECORD_LITERAL for argument in computation.children)
                                or self._function_cps_forwardable(source)
                                or source.metadata.get("cps_sequence_lowered")
                                or source.metadata.get("cps_normalized")
                                or any(
                                    self._cps_effectful_call(child) is not None
                                    for child in self._nodes(source.children)
                                )
                                or any(self._cps_clause_forwards_perform(clause) for clause in node.children[1:])
                                or any(
                                    statement.type
                                    in {
                                        ASTType.CONDITIONAL_STATEMENT,
                                        ASTType.FOR_STATEMENT,
                                        ASTType.LOOP_STATEMENT,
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
                                    for statement in self._nodes(source.children)
                                )
                                or any(
                                    statement.type in {ASTType.FOR_STATEMENT, ASTType.LOOP_STATEMENT}
                                    for child in source.children
                                    if child.type == ASTType.TRY_STATEMENT
                                    for statement in self._nodes(child.value)
                                )
                            )
                        ):
                            runtime = self._emit_runtime_effect_handle(node)
                            if runtime is not None:
                                return self._mark_owned_typeops_result(node, runtime)
                    if source is not None and self._function_has_perform(source):
                        return self._emit_suspended_function_handle(node, source)
                    if (
                        source is not None
                        and id(source) not in self._decorator_chains
                        and not self._function_has_indirect_effect(source)
                        and self._analysis["symbols"][source.value.name].type.effects - {"Blocking"}
                    ):
                        return self._builder.extract_value(self._emit_expression(computation), 1, name="effect_done")
                    sources = self._local_effect_sources(computation)
                    if sources:
                        runtime = self._emit_runtime_effect_handle(node)
                        if runtime is not None:
                            return self._mark_owned_typeops_result(node, runtime)
                        return self._emit_mutable_effect_handle(node, sources)
                    runtime = self._emit_runtime_effect_handle(node)
                    if runtime is not None:
                        return self._mark_owned_typeops_result(node, runtime)
                    pure_method = self._emit_pure_method_handle(node)
                    if pure_method is not None:
                        return pure_method
                if not self._handle_computation_is_pure(computation):
                    raise self._error("Continuation lowering is required for effectful handle expressions")
                return self._emit_expression(computation, expected_type)
            except EffectAbort as aborted:
                return aborted.value
        if expected_type is not None and self._type_substitutions:  # type: ignore[has-type]
            expected_type = self._substitute_type(expected_type, self._type_substitutions)  # type: ignore[attr-defined,has-type]
        if node.type == ASTType.CUSTOM_NUMERIC_LITERAL:
            expanded = node.metadata.get("expanded_expression")
            if not isinstance(expanded, ASTNode):
                raise self._error("Custom numeric literal is missing its analyzed expansion")
            value = self._emit_expression(expanded)
            pending = getattr(self, "_pending_tuple_owners", {})
            owners = pending.pop(id(expanded), [])
            if owners:
                pending[id(node)] = owners
            target_type = expected_type or self._node_semantic_type(node)
            target_llvm = self._llvm_type(target_type)
            if isinstance(target_llvm, (ir.FloatType, ir.DoubleType)):
                return self._promote_float_operand(value, expanded, target_llvm)
            if isinstance(target_llvm, ir.IntType):
                return self._promote_integer_operand(value, expanded, target_llvm)
            if target_type == COMPLEX and not self._is_complex_value(value):
                return self._promote_to_complex(value, expanded)
            if expanded.metadata.get("owned_typeops_result"):
                node.metadata["owned_typeops_result"] = True
            else:
                node.metadata.pop("owned_typeops_result", None)
            return value
        if node.type == ASTType.MATCH_EXPRESSION:
            return self._emit_match_expression(node, expected_type)
        if node.type == ASTType.PIPE_EXPRESSION:
            left, rhs = node.children
            if rhs.type not in {ASTType.IDENTIFIER, ASTType.CALL_EXPRESSION}:
                lowered = self._replace_pipe_placeholder(rhs, left)
                self._synthetic_node_types[id(lowered)] = self._node_semantic_type(node)
                value = self._emit_expression(lowered, expected_type)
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
            self._synthetic_node_types[id(lowered)] = self._analysis["node_types"].get(id(node))
            value = self._emit_expression(lowered, expected_type)
            if lowered.metadata.get("owned_typeops_result"):
                node.metadata["owned_typeops_result"] = True
            else:
                node.metadata.pop("owned_typeops_result", None)
            return value

        semantic_type = (
            expected_type
            if expected_type is not None
            and not (expected_type == COMPLEX and self._node_semantic_type(node) in _WIDENING_SCALARS)
            and (
                node.type
                in {
                    ASTType.NONE_LITERAL,
                    ASTType.ARRAY_LITERAL,
                    ASTType.LIST_LITERAL,
                    ASTType.SET_LITERAL,
                    ASTType.MAP_LITERAL,
                    ASTType.TUPLE_LITERAL,
                    ASTType.INTEGER_LITERAL,
                    ASTType.BYTE_LITERAL,
                    ASTType.CHAR_LITERAL,
                    ASTType.FLOAT_LITERAL,
                    ASTType.BOOLEAN_LITERAL,
                    ASTType.STRING_LITERAL,
                    ASTType.UNARY_EXPRESSION,
                }
                or isinstance(expected_type, (OptionType, ResultType, UnionType))
                or node.type == ASTType.CALL_EXPRESSION
                and self._node_semantic_type(node) is None
                or (node.type == ASTType.TRY_EXPRESSION and not isinstance(expected_type, ResultType))
            )
            else self._node_semantic_type(node)
        )
        if "folded_integer" in node.metadata and semantic_type in _WIDENING_SCALARS:
            return ir.Constant(self._llvm_type(semantic_type), node.metadata["folded_integer"])
        resolved_symbol = node.metadata.get("resolved_symbol")
        codegen_name = node.metadata.get("codegen_name")
        source_binding = (
            node.type == ASTType.IDENTIFIER
            and not node.metadata.get("local_function")
            and (
                node.metadata.get("numeric_literal_source_binding")
                or codegen_name is not None
                and getattr(resolved_symbol, "codegen_name", None) == codegen_name
            )
        )
        if (
            node.type == ASTType.IDENTIFIER
            and not isinstance(expected_type, (OptionType, UnionType))
            and not source_binding
        ):
            semantic_type = self._local_semantic_types.get(str(node.value), semantic_type)
        if semantic_type is not None and self._type_substitutions:
            semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
        actual_type = self._node_semantic_type(node)
        if actual_type is not None and self._type_substitutions:
            actual_type = self._substitute_type(actual_type, self._type_substitutions)
        if (
            isinstance(expected_type, ResultType)
            and isinstance(actual_type, ResultType)
            and actual_type != expected_type
            and not self._has_unknown(actual_type)
        ):
            source = self._emit_expression(node)
            result = self._coerce_result_value(source, actual_type, expected_type)
            if node.metadata.get("owned_typeops_result"):
                result = self._acquire_value(result, expected_type)  # type: ignore[attr-defined]
                self._release_expression_temporary(source, actual_type)  # type: ignore[attr-defined]
                self._track_expression_temporary(result, expected_type)  # type: ignore[attr-defined]
            return result
        if expected_type is not None and self._protocol_value_type(expected_type):
            actual_type = self._node_semantic_type(node)
            if self._protocol_value_type(actual_type):
                return self._emit_expression(node)
            if actual_type != expected_type:
                return self._emit_protocol_value(node, expected_type)
        if (
            node.type == ASTType.IDENTIFIER
            and str(node.value) in self._default_values
            and not node.metadata.get("numeric_literal_source_binding")
        ):
            return self._default_values[str(node.value)]
        llvm_type = self._llvm_type(semantic_type)
        if (
            expected_type is not None
            and node.type == ASTType.CALL_EXPRESSION
            and isinstance(expected_type, (ClassType, GenericType))
        ):
            llvm_type = self._llvm_type(expected_type)
        if isinstance(semantic_type, OptionType) and node.type != ASTType.NONE_LITERAL and actual_type != semantic_type:
            source_type = actual_type
            if isinstance(source_type, OptionType):
                source = self._emit_expression(node)
                if node.type in {ASTType.SAFE_MEMBER_EXPRESSION, ASTType.COALESCE_EXPRESSION}:
                    result = self._prepare_destructuring_assignment_value(source, source_type, semantic_type)  # type: ignore[attr-defined]
                    if node.metadata.get("owned_typeops_result"):
                        self._release_expression_temporary(source, source_type)  # type: ignore[attr-defined]
                    else:
                        self._release_managed(source, source_type)  # type: ignore[attr-defined]
                    node.metadata["owned_typeops_result"] = True
                    self._track_expression_temporary(result, semantic_type)  # type: ignore[attr-defined]
                    return result
                result = self._coerce_option_value(source, source_type, semantic_type)
                if node.metadata.get("owned_typeops_result"):
                    result = self._acquire_value(result, semantic_type)  # type: ignore[attr-defined]
                    self._release_expression_temporary(source, source_type)  # type: ignore[attr-defined]
                    self._track_expression_temporary(result, semantic_type)  # type: ignore[attr-defined]
                return result
            payload = self._emit_expression(node, semantic_type.inner)
            tracked_payload = payload
            if source_type == NONE and isinstance(payload.type, ir.VoidType):
                payload = ir.Constant(ir.IntType(8), 0)
            payload = self._coerce_option_payload(payload, semantic_type.inner, node=node, source_type=source_type)
            value = self._builder.insert_value(
                ir.Constant(llvm_type, None), ir.Constant(ir.IntType(1), 1), 0, name="option_present"
            )
            wrapped = self._builder.insert_value(value, payload, 1, name="option_payload")
            if node.metadata.get("owned_typeops_result"):
                self._forget_expression_temporary(tracked_payload)  # type: ignore[attr-defined]
                self._track_expression_temporary(wrapped, semantic_type)  # type: ignore[attr-defined]
            return wrapped
        if isinstance(semantic_type, UnionType) and actual_type != semantic_type:
            source_type = self._node_semantic_type(node)
            actual_type = union_member_for_value(source_type, semantic_type)
            if actual_type is None:
                raise self._error("Union literal does not match any member")
            tag = semantic_type.members.index(actual_type)
            owned_handle = None
            if node.type in {ASTType.INTEGER_LITERAL, ASTType.BYTE_LITERAL} and actual_type in {
                BYTE,
                INT8,
                INT32,
                INT64,
            }:
                payload = ir.Constant(ir.IntType(64), self._integer_literal_value(node))
            elif actual_type == BOOL:
                boolean = self._emit_expression(node)
                payload = self._builder.zext(boolean, ir.IntType(64), name="union_boolean_payload")
            elif actual_type == COMPLEX or self._union_member_managed_handle(actual_type):
                handle = self._emit_expression(node)
                if node.metadata.get("owned_typeops_result"):
                    owned_handle = handle
                if source_type != actual_type:
                    handle = self._coerce_option_payload(handle, actual_type, source_type=source_type)
                payload = self._builder.ptrtoint(handle, ir.IntType(64), name="union_handle_payload")
            elif actual_type in {BYTE, CHAR, INT8, INT32, INT64}:
                payload = self._emit_expression(node)
                if source_type != actual_type:
                    payload = self._coerce_option_payload(payload, actual_type, source_type=source_type)
                if payload.type.width < 64:
                    extend = self._builder.sext if actual_type in {INT8, INT32} else self._builder.zext
                    payload = extend(payload, ir.IntType(64), name="union_integer_payload")
            elif actual_type in {FLOAT32, FLOAT64}:
                value = self._emit_expression(node)
                if source_type != actual_type:
                    value = self._coerce_option_payload(value, actual_type, source_type=source_type)
                bits = ir.IntType(32 if actual_type == FLOAT32 else 64)
                payload = self._builder.bitcast(value, bits, name="union_float_bits")
                if actual_type == FLOAT32:
                    payload = self._builder.zext(payload, ir.IntType(64), name="union_float_payload")
            else:
                raise self._error("Unsupported Union payload type")
            if isinstance(payload, ir.Constant):
                return ir.Constant(llvm_type, [ir.Constant(ir.IntType(8), tag), payload])
            result = self._builder.insert_value(ir.Constant(llvm_type, None), ir.Constant(ir.IntType(8), tag), 0)
            boxed = self._builder.insert_value(result, payload, 1, name="union_payload")
            if owned_handle is not None:
                self._forget_expression_temporary(owned_handle)  # type: ignore[attr-defined]
                self._track_expression_temporary(boxed, semantic_type)  # type: ignore[attr-defined]
            return boxed
        if node.type in {ASTType.INTEGER_LITERAL, ASTType.BYTE_LITERAL}:
            number = self._integer_literal_value(node)
            return ir.Constant(llvm_type, float(number) if semantic_type in {FLOAT32, FLOAT64} else number)
        if node.type == ASTType.CHAR_LITERAL:
            return ir.Constant(llvm_type, ord(decode_char_literal(str(node.value))))
        if node.type == ASTType.BOOLEAN_LITERAL:
            return ir.Constant(llvm_type, str(node.value).lower() == "true")
        if node.type == ASTType.FLOAT_LITERAL:
            return ir.Constant(llvm_type, float(str(node.value).replace("_", "")))
        if node.type == ASTType.COMPLEX_LITERAL:
            slot = self._entry_alloca(self._complex_type, "complex_literal")
            value = ir.Constant(self._complex_type, None)
            value = self._builder.insert_value(value, ir.Constant(ir.DoubleType(), 0.0), 0, name="complex_real")
            imaginary_literal = str(node.value)[:-1].replace("_", "")
            try:
                imaginary = (
                    float(int(imaginary_literal, 0))
                    if imaginary_literal.lower().startswith(("0x", "0o", "0b"))
                    else float(imaginary_literal)
                )
            except OverflowError:
                raise self._error("Complex literal component is out of range for float64") from None
            value = self._builder.insert_value(value, ir.Constant(ir.DoubleType(), imaginary), 1, name="complex_imag")
            self._builder.store(value, slot)
            return slot
        if node.type == ASTType.STRING_LITERAL:
            return self._emit_string_value(str(node.value))
        if node.type == ASTType.SPREAD_EXPRESSION and "builtin_spread_type" in node.metadata:
            source = node.children[0]
            source_type = self._substitute_type(node.metadata["builtin_spread_type"], self._type_substitutions)  # type: ignore[attr-defined,has-type]
            value = self._emit_expression(source)
            element_type = source_type.elements[0]
            element = self._acquire_value(self._builder.extract_value(value, 0), element_type)  # type: ignore[attr-defined]
            if source.metadata.get("owned_typeops_result"):
                self._release_expression_temporary(value, source_type)  # type: ignore[attr-defined]
            elif self._is_raw_typeops_literal(source):  # type: ignore[attr-defined]
                self._release_raw_typeops_argument(source, value, source_type)  # type: ignore[attr-defined]
            elif self._member_access_returns_call(source) or source.type not in {  # type: ignore[attr-defined]
                ASTType.IDENTIFIER,
                ASTType.CLASS_MEMBER_ACCESS,
                ASTType.ASSIGNMENT_EXPRESSION,
            }:
                self._release_managed(value, source_type)  # type: ignore[attr-defined]
                getattr(self, "_pending_tuple_owners", {}).pop(id(source), None)
            self._track_expression_temporary(element, element_type)  # type: ignore[attr-defined]
            if node.metadata.get("result_spread_payload"):
                node.metadata["owned_typeops_result"] = True
            return element
        if node.type == ASTType.RANGE_EXPRESSION:
            if not isinstance(semantic_type, RangeType) or semantic_type.element not in {BYTE, INT8, INT32, INT64}:
                raise self._error("First-class ranges require integer bounds")
            start = self._emit_expression(node.children[0], semantic_type.element)
            stop = self._emit_expression(node.children[1], semantic_type.element)
            if semantic_type.element in {BYTE, INT8}:
                extension = self._builder.zext if semantic_type.element == BYTE else self._builder.sext
                start = extension(start, ir.IntType(32))
                stop = extension(stop, ir.IntType(32))
            ascending = self._builder.icmp_signed("<=", start, stop)
            step = self._builder.select(ascending, ir.Constant(start.type, 1), ir.Constant(start.type, -1))
            return self._emit_range_value(start, stop, step, ir.Constant(ir.IntType(8), int(semantic_type.inclusive)))
        if node.type == ASTType.STRING_TEMPLATE:
            return self._emit_string_template(node)
        if node.type == ASTType.RECORD_LITERAL:
            return self._emit_record_literal(node, semantic_type)
        if node.type == ASTType.TUPLE_LITERAL:
            if not isinstance(semantic_type, TupleType):
                raise self._error("Tuple literal has no tuple semantic type")
            if semantic_type.variadic:
                return self._emit_tuple(node, semantic_type.elements[0])
            value = ir.Constant(llvm_type, None)
            temporary_start = len(getattr(self, "_expression_temporaries", ()))
            owned_elements = []
            pending_tuples: dict[int, list[tuple[ASTNode, ir.Value, object]]] = getattr(
                self, "_pending_tuple_owners", {}
            )
            setattr(self, "_pending_tuple_owners", pending_tuples)
            for index, (child, child_type) in enumerate(zip(node.children, semantic_type.elements, strict=True)):
                child.metadata.pop("tuple_transferred", None)
                element = self._emit_expression(child, child_type)
                if child_type == NONE and isinstance(element.type, ir.VoidType):
                    element = ir.Constant(ir.IntType(8), 0)
                elif element.type != self._llvm_type(child_type):
                    element = self._coerce_option_payload(
                        element, child_type, source_type=self._node_semantic_type(child)
                    )
                copied = self._record_field_requires_copy(child_type) or isinstance(child_type, ClassType)
                nested_owners = pending_tuples.pop(id(child), [])
                if not copied:
                    for owner_node, owner_value, owner_type in nested_owners:
                        self._track_expression_temporary(owner_value, owner_type)  # type: ignore[attr-defined]
                        owned_elements.append((owner_node, owner_value, owner_type))
                if child.metadata.get("owned_typeops_result") and not copied:
                    owned_elements.append((child, element, child_type))
                elif (
                    not copied
                    and not nested_owners
                    and child.type != ASTType.TUPLE_LITERAL
                    and (
                        not self._junction_expression_is_borrowed(child)  # type: ignore[attr-defined]
                        or self._member_access_returns_call(child)  # type: ignore[attr-defined]
                    )
                    and not self._type_ops_contains_complex(child_type)  # type: ignore[attr-defined]
                    and (
                        self._managed_runtime(child_type, "release") is not None  # type: ignore[attr-defined]
                        or self._managed_value_needs_traversal(child_type)  # type: ignore[attr-defined]
                    )
                ):
                    self._track_expression_temporary(element, child_type)  # type: ignore[attr-defined]
                    owned_elements.append((child, element, child_type))
                if copied:
                    source = element
                    element = self._copy_frozen_record_field(
                        element,
                        child_type,
                        retain_borrowed=True,
                    )
                    if self._type_ops_contains_complex(child_type):  # type: ignore[attr-defined]
                        snapshot = element
                        element = self._acquire_value(snapshot, child_type)  # type: ignore[attr-defined]
                        self._release_managed(snapshot, child_type)  # type: ignore[attr-defined]
                    if child.metadata.get("owned_typeops_result"):
                        self._release_expression_temporary(source, child_type)  # type: ignore[attr-defined]
                    elif self._is_raw_typeops_literal(child):  # type: ignore[attr-defined]
                        self._release_raw_typeops_argument(child, source, child_type)  # type: ignore[attr-defined]
                    elif not self._junction_expression_is_borrowed(child):
                        self._release_managed(source, child_type)
                    self._track_expression_temporary(element, child_type)  # type: ignore[attr-defined]
                    owned_elements.append((child, element, child_type))
                if child.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.ASSIGNMENT_EXPRESSION} and (
                    not self._member_access_returns_call(child)  # type: ignore[attr-defined]
                ):
                    if not copied and not child.metadata.get("owned_typeops_result"):
                        if self._type_ops_contains_complex(child_type):  # type: ignore[attr-defined]
                            element = self._acquire_value(element, child_type)  # type: ignore[attr-defined]
                            self._track_expression_temporary(element, child_type)  # type: ignore[attr-defined]
                            owned_elements.append((child, element, child_type))
                        else:
                            self._retain_managed(element, child_type)
                        if not self._type_ops_contains_complex(child_type) and (  # type: ignore[attr-defined]
                            self._managed_runtime(child_type, "release") is not None  # type: ignore[attr-defined]
                            or self._managed_value_needs_traversal(child_type)  # type: ignore[attr-defined]
                        ):
                            self._track_expression_temporary(element, child_type)  # type: ignore[attr-defined]
                            owned_elements.append((child, element, child_type))
                value = self._builder.insert_value(value, element, index, name=f"tuple_element_{index}")
            self._handoff_aggregate_owners(node, owned_elements, start=temporary_start)  # type: ignore[attr-defined]
            return value
        if node.type == ASTType.ARRAY_LITERAL:
            element_type = semantic_type.element if isinstance(semantic_type, ArrayType) else INT32
            return self._emit_array(node, element_type)
        if node.type == ASTType.LIST_LITERAL:
            collection_type = semantic_type
            return self._emit_list(
                node, collection_type.element if isinstance(collection_type, CollectionType) else INT32
            )
        if node.type == ASTType.SET_LITERAL:
            if isinstance(semantic_type, MapType):
                return self._emit_map(node, semantic_type.key, semantic_type.value)
            return self._emit_set(node, semantic_type.element if isinstance(semantic_type, CollectionType) else INT32)
        if node.type == ASTType.MAP_LITERAL:
            map_type = semantic_type
            if isinstance(map_type, MapType):
                return self._emit_map(node, map_type.key, map_type.value)
            raise self._error("Map literal has no map semantic type")
        if node.type == ASTType.NONE_LITERAL:
            if semantic_type == NONE:
                return ir.Constant(ir.IntType(8), 0)
            payload_type = llvm_type.elements[1]
            payload = (
                ir.Constant(payload_type, None)
                if isinstance(
                    payload_type, (ir.PointerType, ir.LiteralStructType, ir.IdentifiedStructType, ir.ArrayType)
                )
                else ir.Constant(payload_type, 0)
            )
            return ir.Constant(llvm_type, [ir.Constant(ir.IntType(1), 0), payload])
        if node.type == ASTType.IDENTIFIER:
            if node.metadata.get("local_function") and node.metadata.get("function_declaration_id") is not None:
                type_arguments = tuple(
                    self._substitute_type(argument, self._type_substitutions)
                    for argument in node.metadata.get("resolved_type_arguments", ())
                )
                slot = self._generic_local_slots.get((node.metadata["function_declaration_id"], type_arguments))
                if slot is not None:
                    return self._builder.load(slot, name=str(node.value))
            symbol = node.metadata.get("resolved_symbol") or self._analysis["symbols"].get(str(node.value))
            codegen_name = node.metadata.get("codegen_name") or getattr(symbol, "codegen_name", None)
            source_binding = (
                codegen_name is not None
                and getattr(symbol, "codegen_name", None) == codegen_name
                and not node.metadata.get("local_function")
            ) or bool(node.metadata.get("numeric_literal_source_binding"))
            slot = self._locals.get(str(node.value))
            if slot is not None and (
                not source_binding or slot is getattr(self, "_junction_branch_view_slots", {}).get(str(node.value))
            ):
                return self._builder.load(slot, name=str(node.value))
            if not source_binding:
                capture = self._active_captures.get(str(node.value))
                if capture is not None:
                    environment, _, index = capture
                    field_pointer = self._builder.gep(
                        environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                    )
                    return self._builder.load(field_pointer, name=str(node.value))
                recursive = getattr(self, "_recursive_functions", {}).get(str(node.value))
                if recursive is not None:
                    function, environment, signature = recursive
                    value = self._builder.insert_value(
                        ir.Constant(self._callable_value_type(signature), None), function, 0, name="recursive_function"
                    )
                    return self._builder.insert_value(value, environment, 1, name="recursive_closure")
            if codegen_name and not isinstance(getattr(symbol, "type", None), FunctionType):
                constant_integer = getattr(symbol, "compile_time_integer", None)
                if constant_integer is not None and not getattr(symbol, "is_mutable", True):
                    return ir.Constant(self._llvm_type(symbol.type), constant_integer)
                global_value = self.module.globals.get(codegen_name)
                if not isinstance(global_value, ir.GlobalVariable):
                    global_value = ir.GlobalVariable(self.module, self._llvm_type(symbol.type), name=codegen_name)
                return self._builder.load(global_value, name=str(node.value))
            function_name = codegen_name or str(node.value)
            if node.metadata.get("local_function") and node.metadata.get("function_declaration_id") is not None:
                function_name = f"{function_name}.local.{node.metadata['function_declaration_id']}"
            resolved_type_arguments = node.metadata.get("resolved_type_arguments")
            if resolved_type_arguments:
                resolved_type_arguments = tuple(
                    self._substitute_type(argument, self._type_substitutions) for argument in resolved_type_arguments
                )
                function_name = self._specialized_function_name(function_name, resolved_type_arguments)
            function = self.module.globals.get(function_name)
            if (
                not isinstance(function, ir.Function)
                and (node.metadata.get("codegen_name") or getattr(symbol, "codegen_name", None))
                and isinstance(getattr(symbol, "type", None), FunctionType)
            ):
                signature = self._substitute_type(
                    node.metadata.get("specialized_signature", symbol.type), self._type_substitutions
                )
                function = ir.Function(self.module, self._callable_function_type(signature), name=function_name)
            if isinstance(function, ir.Function):
                signature = semantic_type
                if not isinstance(signature, FunctionType):
                    raise self._error(f"Function '{node.value}' is missing a signature")
                callable_type = self._callable_value_type(signature)
                value = self._builder.insert_value(
                    ir.Constant(callable_type, None), function, 0, name="callable_function"
                )
                return self._builder.insert_value(value, self._null_environment(), 1, name="callable")
            raise self._error(f"Cannot lower unresolved identifier '{node.value}'")
        if node.type == ASTType.CALL_EXPRESSION:
            if node.value == "super":
                if not self._current_class:
                    raise self._error("Cannot lower super outside a class")
                current_symbol = self._analysis["symbols"][self._current_class]
                if len(current_symbol.mro) < 2:
                    raise self._error("Cannot lower super without a parent class")
                receiver = self._builder.load(self._locals["self"], name="self")
                owner_index = self._constructor_owner_index
                if owner_index is None:
                    owner_index = 0
                next_index = owner_index + 1
                if next_index >= len(current_symbol.mro):
                    return receiver
                names = node.metadata.get("bound_argument_names", ())
                if any(child.type == ASTType.SPREAD_EXPRESSION for child in node.children):
                    arguments, temporaries = self._emit_call_arguments(  # type: ignore[attr-defined]
                        node.children,
                        node.metadata.get("bound_arguments"),
                        names,
                        node.metadata.get("bound_argument_defaults"),
                        argument_types=node.metadata.get("bound_argument_types"),
                        source_indices=node.metadata.get("bound_argument_source_indices"),
                    )
                    previous_defaults = self._default_values  # type: ignore[has-type]
                    self._default_values = dict(previous_defaults)
                    placeholders = []
                    for index, (argument, kind) in enumerate(
                        zip(arguments, node.metadata.get("bound_argument_types", ()), strict=True)
                    ):
                        placeholder = ASTNode(type=ASTType.IDENTIFIER, value=f"$super_spread_{index}")
                        self._analysis["node_types"][id(placeholder)] = kind  # type: ignore[attr-defined]
                        self._default_values[str(placeholder.value)] = argument
                        placeholders.append(placeholder)
                    values = {**self._constructor_values, **dict(zip(names, placeholders, strict=True))}
                    try:
                        self._emit_constructor_chain(self._current_class, next_index, values)
                    finally:
                        self._default_values = previous_defaults
                        for placeholder in placeholders:
                            self._analysis["node_types"].pop(id(placeholder), None)  # type: ignore[attr-defined]
                    self._release_call_temporaries(temporaries)  # type: ignore[attr-defined]
                    return receiver
                values = dict(zip(names, node.metadata.get("bound_arguments", ()), strict=False))
                values = {**self._constructor_values, **values}
                self._emit_constructor_chain(self._current_class, next_index, values)
                return receiver
            spread_arguments = node.metadata.get("builtin_spread_arguments")
            if (
                spread_arguments is not None
                and node.value in {"len", "abs", "iter", "next", "to_list", "Ok", "Err"}
                and self._is_builtin_call(node.value, node)
            ):
                argument_type = self._node_semantic_type(spread_arguments[0])
                values, temporaries = self._emit_call_arguments(  # type: ignore[attr-defined]
                    node.children, spread_arguments, argument_types=(argument_type,), source_indices=[0]
                )
                argument = ASTNode(type=ASTType.IDENTIFIER, value="$unary_spread_value", token=node.token)
                transfer_payload = (
                    node.value in {"Ok", "Err"}
                    and self._type_ops_contains_complex(argument_type)  # type: ignore[attr-defined]
                    and any(value is values[0] for value, _ in temporaries)
                )
                if transfer_payload:
                    argument.metadata["owned_typeops_result"] = True
                call = ASTNode(type=node.type, value=node.value, children=[argument], token=node.token)
                call.metadata["is_builtin_call"] = True
                self._analysis["node_types"][id(argument)] = argument_type  # type: ignore[attr-defined]
                self._analysis["node_types"][id(call)] = semantic_type  # type: ignore[attr-defined]
                previous_defaults = self._default_values  # type: ignore[has-type]
                self._default_values = {**previous_defaults, str(argument.value): values[0]}
                try:
                    result = self._emit_expression(call, expected_type)
                finally:
                    self._default_values = previous_defaults
                    self._analysis["node_types"].pop(id(argument), None)  # type: ignore[attr-defined]
                    self._analysis["node_types"].pop(id(call), None)  # type: ignore[attr-defined]
                if call.metadata.get("owned_typeops_result"):
                    node.metadata["owned_typeops_result"] = True
                if transfer_payload:
                    temporaries = [(value, kind) for value, kind in temporaries if value is not values[0]]
                self._release_call_temporaries(temporaries)  # type: ignore[attr-defined]
                return result
            if node.value in {"Ok", "Err"} and self._is_builtin_call(node.value, node):
                if not isinstance(semantic_type, ResultType):
                    raise self._error(f"{node.value} requires a concrete Result type")
                is_ok = node.value == "Ok"
                payload_type = semantic_type.success if is_ok else semantic_type.error
                if payload_type == NONE:
                    if node.children[0].metadata.get("result_spread_payload"):
                        self._emit_expression(node.children[0], payload_type)
                    payload = ir.Constant(ir.IntType(8), 0)
                else:
                    payload = self._emit_expression(node.children[0], payload_type)
                    tracked_payload = payload
                    payload = self._coerce_option_payload(
                        payload,
                        payload_type,
                        node=node.children[0],
                        source_type=self._analysis["node_types"].get(id(node.children[0])),
                    )
                if self._junction_expression_is_borrowed(node.children[0]):  # type: ignore[attr-defined]
                    self._retain_managed(payload, payload_type)
                value = ir.Constant(llvm_type, None)
                value = self._builder.insert_value(value, ir.Constant(ir.IntType(8), 1 if is_ok else 0), 0)
                result = self._builder.insert_value(value, payload, 1 if is_ok else 2)
                pending_owners = getattr(self, "_pending_tuple_owners", {})
                nested_owners = pending_owners.pop(id(node.children[0]), [])
                if payload_type != NONE and node.children[0].metadata.get("owned_typeops_result"):
                    self._forget_expression_temporary(tracked_payload)  # type: ignore[attr-defined]
                    self._track_expression_temporary(result, semantic_type)  # type: ignore[attr-defined]
                    node.metadata["owned_typeops_result"] = True
                else:
                    node.metadata.pop("owned_typeops_result", None)
                    if nested_owners:
                        pending_owners[id(node)] = nested_owners
                return result
            if node.value == "print" and self._is_builtin_call(node.value, node):
                return self._emit_builtin_print(node)
            if node.value == "input" and self._is_builtin_call(node.value, node):
                if "builtin_spread_arguments" in node.metadata:
                    for argument in node.children:
                        self._emit_expression(argument.children[0])
                return self._emit_builtin_input()
            if node.value == "range" and self._is_builtin_call(node.value, node):
                return self._emit_builtin_range(node)
            if node.value == "iter" and self._is_builtin_call(node.value, node):
                return self._emit_builtin_iter(node)
            if node.value == "next" and self._is_builtin_call(node.value, node):
                return self._emit_builtin_next(node)
            if node.value == "take" and self._is_builtin_call(node.value, node):
                return self._emit_builtin_adapter(node, skip=False)
            if node.value == "skip" and self._is_builtin_call(node.value, node):
                return self._emit_builtin_adapter(node, skip=True)
            if node.value == "transform" and self._is_builtin_call(node.value, node):
                return self._emit_callback_adapter(node, filter_values=False)
            if node.value == "filter" and self._is_builtin_call(node.value, node):
                return self._emit_callback_adapter(node, filter_values=True)
            if node.value == "to_list" and self._is_builtin_call(node.value, node):
                return self._emit_builtin_to_list(node)
            if node.value == "reduce" and self._is_builtin_call(node.value, node):
                return self._emit_builtin_reduce(node)
            if node.value == "each" and self._is_builtin_call(node.value, node):
                return self._emit_builtin_each(node)
            if node.value == "len" and self._is_builtin_call(node.value, node):
                return self._emit_builtin_len(node, llvm_type)
            if node.value == "abs" and self._is_builtin_call(node.value, node):
                return self._emit_builtin_abs(node)
            if node.value == "min" and self._is_builtin_call(node.value, node):
                return self._emit_builtin_minmax(node, take_min=True)
            if node.value == "max" and self._is_builtin_call(node.value, node):
                return self._emit_builtin_minmax(node, take_min=False)
            constructor_name = node.metadata.get("codegen_name", str(node.value))
            resolved_type_arguments = node.metadata.get("resolved_type_arguments")
            if resolved_type_arguments:
                constructor_name = self._specialized_class_name(constructor_name, tuple(resolved_type_arguments))
            if constructor_name in self._class_types:
                constructor = self.module.globals.get(f"{constructor_name}.new")
                if isinstance(constructor, ir.Function):
                    arguments, temporaries = self._emit_call_arguments(
                        node.children,
                        node.metadata.get("bound_arguments"),
                        node.metadata.get("bound_argument_names"),
                        node.metadata.get("bound_argument_defaults"),
                        argument_types=node.metadata.get("bound_argument_types"),
                        source_indices=node.metadata.get("bound_argument_source_indices"),
                    )
                    result = self._builder.call(constructor, arguments, name="constructor_call")
                    self._release_call_temporaries(temporaries)
                    if (
                        result.type != llvm_type
                        and isinstance(result.type, ir.PointerType)
                        and isinstance(llvm_type, ir.PointerType)
                    ):
                        result = self._builder.bitcast(result, llvm_type, name="base_constructor_result")
                    return result
                if node.children:
                    _, temporaries = self._emit_call_arguments(
                        node.children,
                        node.metadata.get("bound_arguments"),
                        argument_types=node.metadata.get("bound_argument_types"),
                        source_indices=node.metadata.get("bound_argument_source_indices"),
                    )
                    self._release_call_temporaries(temporaries)
                substitutions = {}
                if isinstance(semantic_type, GenericType):
                    symbol = self._analysis["symbols"].get(semantic_type.base.name)
                    substitutions = dict(
                        zip(getattr(symbol, "type_parameters", ()), semantic_type.arguments, strict=True)
                    )
                result = self._emit_empty_class_instance(
                    constructor_name, self._llvm_type(semantic_type), substitutions
                )
                if (
                    result.type != llvm_type
                    and isinstance(result.type, ir.PointerType)
                    and isinstance(llvm_type, ir.PointerType)
                ):
                    result = self._builder.bitcast(result, llvm_type, name="base_constructor_result")
                return result
            function_name = node.metadata.get("codegen_name", str(node.value))
            if node.metadata.get("local_function") and node.metadata.get("function_declaration_id") is not None:
                function_name = f"{function_name}.local.{node.metadata['function_declaration_id']}"
            resolved_type_arguments = node.metadata.get("resolved_type_arguments")
            if resolved_type_arguments:
                resolved_type_arguments = tuple(
                    self._substitute_type(argument, self._type_substitutions) for argument in resolved_type_arguments
                )
                function_name = self._specialized_function_name(function_name, resolved_type_arguments)
            function = self.module.globals.get(function_name)
            symbol = node.metadata.get("resolved_symbol") or self._analysis["symbols"].get(str(node.value))
            if (
                not isinstance(function, ir.Function)
                and node.metadata.get("codegen_name")
                and isinstance(getattr(symbol, "type", None), FunctionType)
            ):
                signature = self._substitute_type(
                    node.metadata.get("specialized_signature", symbol.type), self._type_substitutions
                )
                function = ir.Function(self.module, self._callable_function_type(signature), name=function_name)
            arguments, temporaries = self._emit_call_arguments(
                node.children,
                node.metadata.get("bound_arguments"),
                node.metadata.get("bound_argument_names"),
                node.metadata.get("bound_argument_defaults"),
                argument_types=node.metadata.get("bound_argument_types"),
                source_indices=node.metadata.get("bound_argument_source_indices"),
            )
            if str(node.value) in self._default_values and isinstance(
                self._default_types.get(str(node.value)),  # type: ignore[attr-defined]
                FunctionType,
            ):
                closure = self._default_values[str(node.value)]
                function_pointer = self._builder.extract_value(closure, 0, name="closure_function")  # type: ignore[attr-defined]
                environment = self._builder.extract_value(closure, 1, name="closure_environment")  # type: ignore[attr-defined]
                result = self._builder.call(function_pointer, [environment, *arguments], name="closure_call")  # type: ignore[attr-defined]
                self._release_call_temporaries(temporaries)  # type: ignore[attr-defined]
                return self._mark_owned_typeops_result(node, result)  # type: ignore[attr-defined]
            if node.metadata.get("local_function") and node.metadata.get("function_declaration_id") is not None:
                type_arguments = tuple(
                    self._substitute_type(argument, self._type_substitutions)
                    for argument in node.metadata.get("resolved_type_arguments", ())
                )
                slot = self._generic_local_slots.get((node.metadata["function_declaration_id"], type_arguments))
                if slot is not None:
                    closure = self._builder.load(slot, name="generic_local_closure")
                    function_pointer = self._builder.extract_value(closure, 0, name="closure_function")
                    environment = self._builder.extract_value(closure, 1, name="closure_environment")
                    result = self._builder.call(function_pointer, [environment, *arguments], name="closure_call")
                    self._release_call_temporaries(temporaries)
                    return self._mark_owned_typeops_result(node, result)
            recursive = getattr(self, "_recursive_functions", {}).get(str(node.value))
            if recursive is not None:
                function, environment, _ = recursive
                result = self._builder.call(function, [environment, *arguments], name="recursive_call")
                self._release_call_temporaries(temporaries)
                return self._mark_owned_typeops_result(node, result)
            if (
                isinstance(symbol, FunctionSymbol)
                and not node.metadata.get("local_function")
                and isinstance(function, ir.Function)
            ):
                result = self._builder.call(function, [self._null_environment(), *arguments], name="call")
                self._release_call_temporaries(temporaries)
                return self._mark_owned_typeops_result(node, result)
            slot = self._locals.get(str(node.value))
            if slot is not None:
                closure = self._builder.load(slot, name="closure")
                function_pointer = self._builder.extract_value(closure, 0, name="closure_function")
                environment = self._builder.extract_value(closure, 1, name="closure_environment")
                result = self._builder.call(function_pointer, [environment, *arguments], name="closure_call")
                self._release_call_temporaries(temporaries)
                return self._mark_owned_typeops_result(node, result)
            if isinstance(function, ir.Function):
                result = self._builder.call(function, [self._null_environment(), *arguments], name="call")
                self._release_call_temporaries(temporaries)
                return self._mark_owned_typeops_result(node, result)
            capture = self._active_captures.get(str(node.value))
            if capture is not None:
                environment, _, index = capture
                field_pointer = self._builder.gep(
                    environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                )
                closure = self._builder.load(field_pointer, name="closure")
                function_pointer = self._builder.extract_value(closure, 0, name="closure_function")
                environment = self._builder.extract_value(closure, 1, name="closure_environment")
                result = self._builder.call(function_pointer, [environment, *arguments], name="closure_call")
                self._release_call_temporaries(temporaries)
                return self._mark_owned_typeops_result(node, result)
            raise self._error(f"Cannot lower unresolved function '{node.value}'")
        if node.type == ASTType.LAMBDA_EXPRESSION:
            return self._emit_lambda(node)
        if node.type == ASTType.UNARY_EXPRESSION:
            number = None if node.metadata.get("negate_custom_payload") else signed_integer_literal(node)
            if number is not None and semantic_type in _WIDENING_SCALARS:
                return ir.Constant(llvm_type, float(number) if semantic_type in {FLOAT32, FLOAT64} else number)
            return self._emit_unary_expression(node, semantic_type)
        if node.type == ASTType.TERNARY_EXPRESSION:
            return self._emit_ternary_expression(node, semantic_type)
        if node.type == ASTType.COALESCE_EXPRESSION:
            return self._emit_coalesce(node, semantic_type)  # type: ignore[attr-defined]
        if node.type == ASTType.SAFE_MEMBER_EXPRESSION:
            return self._emit_safe_member(node, semantic_type)  # type: ignore[attr-defined]
        if node.type == ASTType.TRY_EXPRESSION:
            return self._emit_try_expression(node, semantic_type)
        if node.type == ASTType.CLASS_MEMBER_ACCESS:
            return self._emit_member_access(node)
        if node.type == ASTType.ASSIGNMENT_EXPRESSION:
            return self._emit_assignment(node)
        if node.type == ASTType.CHAINED_COMPARISON_EXPRESSION:
            return self._emit_chained_comparison_expression(node)
        if node.type == ASTType.LOGICAL_EXPRESSION:
            operator = (node.value.value if hasattr(node.value, "value") else str(node.value)).lower()
            if operator in SPECIAL_COMPARISONS:
                return emit_membership_or_identity(cast("CodeGenerator", self), node, operator)
            left = self._emit_expression(node.children[0])
            if node.children[0].type == ASTType.STRING_LITERAL:
                self._track_expression_temporary(left, STRING)  # type: ignore[attr-defined]
            for _, owner, owner_type in getattr(self, "_pending_tuple_owners", {}).pop(id(node.children[0]), []):
                self._track_expression_temporary(owner, owner_type)  # type: ignore[attr-defined]
            if operator in {"and", "or"} and all(self._node_semantic_type(child) == BOOL for child in node.children):
                function = self._builder.function  # type: ignore[attr-defined]
                left_block = self._builder.block  # type: ignore[attr-defined]
                right_block = function.append_basic_block("logical_right")
                merge_block = function.append_basic_block("logical_merge")
                if operator == "and":
                    self._builder.cbranch(left, right_block, merge_block)  # type: ignore[attr-defined]
                else:
                    self._builder.cbranch(left, merge_block, right_block)  # type: ignore[attr-defined]
                self._builder.position_at_end(right_block)  # type: ignore[attr-defined]
                temporary_start = len(self._expression_temporaries)  # type: ignore[has-type]
                right = self._emit_expression(node.children[1])
                self._release_expression_temporaries(self._expression_temporaries[temporary_start:])  # type: ignore[attr-defined,has-type]
                right_end = self._builder.block  # type: ignore[attr-defined]
                self._builder.branch(merge_block)  # type: ignore[attr-defined]
                self._builder.position_at_end(merge_block)  # type: ignore[attr-defined]
                result = self._builder.phi(ir.IntType(1), name="logical_result")  # type: ignore[attr-defined]
                result.add_incoming(ir.Constant(ir.IntType(1), operator == "or"), left_block)
                result.add_incoming(right, right_end)
                return result
            right = self._emit_expression(node.children[1])
            if node.children[1].type == ASTType.STRING_LITERAL:
                self._track_expression_temporary(right, STRING)  # type: ignore[attr-defined]
            for _, owner, owner_type in getattr(self, "_pending_tuple_owners", {}).pop(id(node.children[1]), []):
                self._track_expression_temporary(owner, owner_type)  # type: ignore[attr-defined]
            if operator == "and":
                return self._builder.and_(left, right, name="logical_and")
            if operator == "or":
                return self._builder.or_(left, right, name="logical_or")
            return self._emit_comparison(node, left, right, operator)
        if node.type == ASTType.BINARY_EXPRESSION:
            operator = (
                str(node.value[1])
                if isinstance(node.value, list) and len(node.value) == 3
                else (node.value.value if hasattr(node.value, "value") else str(node.value))
            )
            left = self._emit_expression(node.children[0])
            if (
                operator == "+"
                and left.type == self._effect_outcome_type(INT32)
                and node.children[1].type == ASTType.CALL_EXPRESSION
            ):
                suffix = node.children[1]
                source = self._effect_source(suffix)
                signature = suffix.metadata.get("specialized_signature") or getattr(
                    suffix.metadata.get("resolved_symbol"), "type", None
                )
                if (
                    source is not None
                    and isinstance(signature, FunctionType)
                    and not signature.effects
                    and not signature.parameters
                    and not suffix.children
                    and signature.returns == INT32
                    and id(source) not in self._decorator_chains
                ):
                    symbol = self._analysis["symbols"][source.value.name]
                    function = self.module.globals.get(symbol.codegen_name or source.value.name)
                    if isinstance(function, ir.Function):
                        return self._emit_cps_mapped_step(left, function, node.children[0], deferred=True)
                raise self._error("Continuation lowering requires a deferred pure suffix")
            right = self._emit_expression(node.children[1])
            if (
                operator == "+"
                and self._node_semantic_type(node) == INT32
                and left.type == self._effect_outcome_type(INT32)
                and right.type == ir.IntType(32)
            ):
                return self._emit_cps_mapped_step(left, right, node.children[0])
            complex_operands = {
                self._analysis["node_types"].get(id(node.children[0])),
                self._analysis["node_types"].get(id(node.children[1])),
            }
            if self._analysis["node_types"].get(id(node)) == COMPLEX or COMPLEX in complex_operands:
                if not self._is_complex_value(left):
                    left = self._promote_to_complex(left, node.children[0])
                if not self._is_complex_value(right):
                    right = self._promote_to_complex(right, node.children[1])
            left_type = self._analysis["node_types"].get(id(node.children[0]))
            if operator in {"==", "!="} and (
                isinstance(left_type, (OptionType, ResultType, ClassType))
                or (isinstance(left_type, GenericType) and isinstance(left_type.base, ClassType))
            ):
                result = self._emit_typeops_equality(left, right, left_type)
                return (
                    self._builder.xor(result, ir.Constant(ir.IntType(1), 1), name="tagged_not_equal")
                    if operator == "!="
                    else result
                )
            if operator in {"==", "!="} and self._is_complex_value(left) and self._is_complex_value(right):
                return self._emit_complex_compare(operator, left, right)
            if isinstance(llvm_type, ir.IntType):
                left = self._promote_integer_operand(left, node.children[0], llvm_type)
                right = self._promote_integer_operand(right, node.children[1], llvm_type)
            elif isinstance(llvm_type, (ir.FloatType, ir.DoubleType)):
                left = self._promote_float_operand(left, node.children[0], llvm_type)
                right = self._promote_float_operand(right, node.children[1], llvm_type)
            operations = {
                "+": self._builder.add,
                "-": self._builder.sub,
                "*": self._builder.mul,
                "&": self._builder.and_,
                "|": self._builder.or_,
                "^": self._builder.xor,
                "<<": self._builder.shl,
                ">>": self._builder.lshr,
            }
            if operator == "//":
                self._guard_nonzero(right)
                return self._builder.sdiv(left, right, name="value")
            if operator == "%":
                self._guard_nonzero(right)
                return self._builder.srem(left, right, name="value")
            if isinstance(llvm_type, (ir.FloatType, ir.DoubleType)):
                float_operations = {
                    "+": self._builder.fadd,
                    "-": self._builder.fsub,
                    "*": self._builder.fmul,
                    "/": self._builder.fdiv,
                }
                operation = float_operations.get(operator)
                if operation is not None:
                    return operation(left, right, name="value")
            if isinstance(llvm_type, ir.IntType) and operator in {"<<", ">>"}:
                shift_width = (
                    32
                    if BYTE
                    in {
                        self._analysis["node_types"].get(id(node.children[0])),
                        self._analysis["node_types"].get(id(node.children[1])),
                    }
                    else llvm_type.width
                )
                self._guard_shift_count(right, shift_width)
                return operations[operator](left, right, name="value")
            if isinstance(llvm_type, ir.IntType) and operator == "**":
                return self._emit_integer_power(left, right)
            if isinstance(llvm_type, ir.IntType) and operator in {"+", "-", "*"}:
                return self._checked_integer_operation(operator, left, right)
            if isinstance(llvm_type, ir.IntType) and operator in {"&", "|", "^"}:
                return operations[operator](left, right, name="value")
            if self._is_complex_value(left) and self._is_complex_value(right):
                return self._emit_complex_binary(operator, left, right)
            operation = operations.get(operator)
            if operation is None:
                raise self._error(f"Unsupported integer operator '{operator}'")
            return operation(left, right, name="value")
        if node.type == ASTType.CAST_EXPRESSION:
            return self._emit_cast_expression(node)
        raise self._error(f"Unsupported main expression: {node.type.value}")

    def _emit_chained_comparison_expression(self, node: ASTNode) -> ir.Value:
        operators = node.value
        operands = node.children
        if len(operands) != len(operators) + 1 or not operators:
            raise self._error("Malformed chained comparison")

        function = self._builder.function
        false_block = function.append_basic_block("comparison_chain_false")
        merge_block = function.append_basic_block("comparison_chain_merge")
        left_node = operands[0]
        incoming_temporaries = len(getattr(self, "_expression_temporaries", []))
        left = self._emit_expression(left_node)
        last_comparison = None
        last_predecessor = None

        for index, operator in enumerate(operators):
            right_node = operands[index + 1]
            right = self._emit_expression(right_node)
            comparison_node = ASTNode(
                type=ASTType.LOGICAL_EXPRESSION,
                value=operator,
                children=[left_node, right_node],
                token=node.metadata["operator_tokens"][index],
            )
            comparison = self._emit_comparison(comparison_node, left, right, operator.value)
            for temporary, temporary_type in reversed(self._expression_temporaries[incoming_temporaries:]):  # type: ignore[has-type]
                if temporary is not right or index + 1 == len(operators):
                    self._release_expression_temporary(temporary, temporary_type)  # type: ignore[attr-defined]
            predecessor = self._builder.block
            if index + 1 == len(operators):
                last_comparison = comparison
                last_predecessor = predecessor
                self._builder.cbranch(comparison, merge_block, false_block)
                continue

            next_block = function.append_basic_block("comparison_chain_next")
            right_temporaries = [
                (value, kind)
                for value, kind in self._expression_temporaries[incoming_temporaries:]  # type: ignore[has-type]
                if value is right
            ]
            failed_block = function.append_basic_block("comparison_chain_cleanup") if right_temporaries else false_block
            self._builder.cbranch(comparison, next_block, failed_block)
            if right_temporaries:
                saved_temporaries = list(self._expression_temporaries)  # type: ignore[has-type]
                self._builder.position_at_end(failed_block)  # type: ignore[attr-defined]
                self._release_expression_temporaries(right_temporaries)  # type: ignore[attr-defined]
                self._builder.branch(false_block)  # type: ignore[attr-defined]
                self._expression_temporaries = saved_temporaries
            self._builder.position_at_end(next_block)
            left_node, left = right_node, right

        self._builder.position_at_end(false_block)
        self._builder.branch(merge_block)
        self._builder.position_at_end(merge_block)
        result = self._builder.phi(ir.IntType(1), name="comparison_chain_result")
        result.add_incoming(ir.Constant(ir.IntType(1), 0), false_block)
        if last_comparison is not None and last_predecessor is not None:
            result.add_incoming(last_comparison, last_predecessor)
        return result

    def _emit_comparison(self, node: ASTNode, left: ir.Value, right: ir.Value, operator: str) -> ir.Value:
        comparisons = {"==": "==", "!=": "!=", "<": "<", "<=": "<=", ">": ">", ">=": ">="}
        predicate = comparisons.get(operator)
        if predicate is None:
            raise self._error(f"Unsupported logical operator '{operator}'")
        left_semantic_type = self._node_semantic_type(node.children[0])
        right_semantic_type = self._node_semantic_type(node.children[1])
        if operator in {"==", "!="} and (left_semantic_type == COMPLEX or right_semantic_type == COMPLEX):
            if not self._is_complex_value(left):
                left = self._promote_to_complex(left, node.children[0])
            if not self._is_complex_value(right):
                right = self._promote_to_complex(right, node.children[1])
        if isinstance(left.type, (ir.FloatType, ir.DoubleType)):
            return self._builder.fcmp_ordered(predicate, left, right, name="comparison")
        if operator in {"==", "!="}:
            record_type = left_semantic_type
            if (
                isinstance(record_type, RecordType)
                or (isinstance(record_type, GenericType) and isinstance(record_type.base, RecordType))
                or isinstance(record_type, OptionType)
                or isinstance(record_type, ResultType)
                or record_type == STRING
                or isinstance(record_type, ClassType)
                or (isinstance(record_type, GenericType) and isinstance(record_type.base, ClassType))
            ):
                result = self._emit_typeops_equality(left, right, record_type)
                if record_type == STRING:
                    for child, value in zip(node.children, (left, right), strict=True):
                        if child.metadata.get("owned_typeops_result") or not self._effect_value_is_borrowed(child):
                            self._release_expression_temporary(value, STRING)
                return (
                    self._builder.xor(result, ir.Constant(ir.IntType(1), 1), name="tagged_not_equal")
                    if operator == "!="
                    else result
                )
        if operator in {"==", "!="} and self._is_complex_value(left) and self._is_complex_value(right):
            return self._emit_complex_compare(operator, left, right)
        if left_semantic_type == BYTE and right_semantic_type == BYTE:
            return self._builder.icmp_unsigned(predicate, left, right, name="comparison")
        return self._builder.icmp_signed(predicate, left, right, name="comparison")

    def _replace_pipe_placeholder(self, node: ASTNode, value: ASTNode) -> ASTNode:
        if node.type == ASTType.IDENTIFIER and node.value == "_":
            return value
        lowered = ASTNode(type=node.type, value=node.value, token=node.token, metadata=dict(node.metadata))
        lowered.children = [self._replace_pipe_placeholder(child, value) for child in node.children]
        semantic_type = self._node_semantic_type(node)
        if semantic_type is not None:
            self._synthetic_node_types[id(lowered)] = semantic_type
        return lowered

    def _emit_typeops_equality(self, left: ir.Value, right: ir.Value, semantic_type: object) -> ir.Value:
        left_slot = self._builder.alloca(left.type, name="tagged_left")
        right_slot = self._builder.alloca(right.type, name="tagged_right")
        self._builder.store(left, left_slot)
        self._builder.store(right, right_slot)
        if self._type_ops_contains_complex(semantic_type):
            callback = self._emit_type_ops_callbacks(semantic_type)[4]
            return self._builder.call(
                callback,
                (self._void_pointer(left_slot), self._void_pointer(right_slot)),
                name="complex_payload_equal",
            )
        descriptor = self._type_ops_descriptor(semantic_type)
        equal = self._builder.load(
            self._builder.gep(descriptor, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 7)])
        )
        equal_type = ir.FunctionType(ir.IntType(1), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer()))
        return self._builder.call(
            self._builder.bitcast(equal, equal_type.as_pointer()),
            (self._void_pointer(left_slot), self._void_pointer(right_slot)),
            name="result_equal" if isinstance(semantic_type, ResultType) else "record_equal",
        )

    def _emit_unary_expression(self, node: ASTNode, semantic_type: object) -> ir.Value:
        operand_node = node.children[0]
        operand_type = self._analysis["node_types"].get(id(operand_node))
        if node.metadata.get("negate_custom_payload"):
            return self._emit_expression(operand_node)
        if (
            node.value == TokenOperator.MINUS
            and operand_node.type == ASTType.INTEGER_LITERAL
            and operand_type in {INT32, INT64}
            and self._integer_literal_value(operand_node) == 1 << (self._llvm_type(operand_type).width - 1)  # type: ignore[attr-defined]
        ):
            return ir.Constant(self._llvm_type(operand_type), -self._integer_literal_value(operand_node))  # type: ignore[attr-defined]
        if node.value in {TokenOperator.INCREMENT, TokenOperator.DECREMENT}:
            old_value = self._read_assignable(operand_node)
            if operand_type == COMPLEX:
                one = ir.Constant(
                    self._complex_type, [ir.Constant(ir.DoubleType(), 1.0), ir.Constant(ir.DoubleType(), 0.0)]
                )
                one_slot = self._entry_alloca(self._complex_type, "postfix_one")
                self._builder.store(one, one_slot)
                new_value = self._emit_complex_binary(
                    "+" if node.value == TokenOperator.INCREMENT else "-", old_value, one_slot
                )
            elif isinstance(old_value.type, ir.IntType):
                new_value = self._checked_integer_operation(
                    "+" if node.value == TokenOperator.INCREMENT else "-",
                    old_value,
                    ir.Constant(old_value.type, 1),
                    result_name="postfix_new",
                    signed=operand_type != BYTE,
                )
            else:
                one = ir.Constant(old_value.type, 1.0)
                new_value = (
                    self._builder.fadd(old_value, one, name="postfix_new")
                    if node.value == TokenOperator.INCREMENT
                    else self._builder.fsub(old_value, one, name="postfix_new")
                )
            if self._type_ops_contains_complex(operand_type):
                old_value = self._acquire_value(old_value, operand_type, track=True)  # type: ignore[attr-defined]
                node.metadata["owned_typeops_result"] = True
            self._write_assignable(operand_node, new_value, operand_type)
            return old_value

        operand = self._emit_expression(operand_node)
        if node.value == TokenKeyword.NOT:
            return self._builder.xor(operand, ir.Constant(ir.IntType(1), 1), name="not_value")
        if operand_type == COMPLEX:
            zero = ir.Constant(
                self._complex_type, [ir.Constant(ir.DoubleType(), 0.0), ir.Constant(ir.DoubleType(), 0.0)]
            )
            zero_slot = self._entry_alloca(self._complex_type, "complex_zero")
            self._builder.store(zero, zero_slot)
            return self._emit_complex_binary("-", zero_slot, operand)
        if node.value == TokenOperator.TILDE:
            return self._builder.xor(operand, ir.Constant(operand.type, -1), name="complement")
        if isinstance(operand.type, ir.IntType):
            result = self._checked_integer_operation("-", ir.Constant(operand.type, 0), operand)
        else:
            result = self._builder.fsub(ir.Constant(operand.type, 0.0), operand, name="negated")
        target = self._llvm_type(semantic_type)
        if isinstance(target, (ir.FloatType, ir.DoubleType)):
            return self._promote_float_operand(result, node, target)
        return result

    def _emit_ternary_expression(self, node: ASTNode, semantic_type: object) -> ir.Value:
        condition = self._emit_expression(node.children[0])
        function = self._builder.function
        then_block = function.append_basic_block("ternary_then")
        else_block = function.append_basic_block("ternary_else")
        merge_block = function.append_basic_block("ternary_merge")
        self._builder.cbranch(condition, then_block, else_block)

        branch_type = semantic_type if isinstance(semantic_type, OptionType) else None
        self._builder.position_at_end(then_block)
        true_node = node.children[1]
        true_value = self._emit_expression(true_node, branch_type)
        true_value = self._coerce_ternary_value(true_value, true_node, semantic_type)
        if self._operand_is_borrowed(true_node):
            self._retain_managed(true_value, semantic_type)
        true_exit = self._builder.block
        self._builder.branch(merge_block)

        self._builder.position_at_end(else_block)
        false_node = node.children[2]
        false_value = self._emit_expression(false_node, branch_type)
        false_value = self._coerce_ternary_value(false_value, false_node, semantic_type)
        if self._operand_is_borrowed(false_node):
            self._retain_managed(false_value, semantic_type)
        false_exit = self._builder.block
        self._builder.branch(merge_block)

        self._builder.position_at_end(merge_block)
        result = self._builder.phi(self._llvm_type(semantic_type), name="ternary_value")
        result.add_incoming(true_value, true_exit)
        result.add_incoming(false_value, false_exit)
        return result

    def _coerce_ternary_value(self, value: ir.Value, node: ASTNode, target_type: object) -> ir.Value:
        source_type = self._analysis["node_types"].get(id(node))
        target_llvm = self._llvm_type(target_type)
        if source_type == target_type or value.type == target_llvm:
            return value
        if isinstance(target_llvm, ir.IntType):
            return self._promote_integer_operand(value, node, target_llvm)
        if isinstance(target_llvm, (ir.FloatType, ir.DoubleType)):
            return self._promote_float_operand(value, node, target_llvm)
        if target_type == COMPLEX and not self._is_complex_value(value):
            return self._promote_to_complex(value, node)
        if isinstance(target_type, OptionType):
            if isinstance(source_type, OptionType):
                return self._coerce_option_value(value, source_type, target_type)
            payload = self._coerce_option_payload(value, target_type.inner, node, source_type)
            option = ir.Constant(target_llvm, None)
            option = self._builder.insert_value(option, ir.Constant(ir.IntType(1), 1), 0, name="option_present")
            return self._builder.insert_value(option, payload, 1, name="option_payload")
        if isinstance(value.type, ir.PointerType) and isinstance(target_llvm, ir.PointerType):
            return self._builder.bitcast(value, target_llvm, name="ternary_pointer_cast")
        if isinstance(source_type, TupleType) and isinstance(target_type, TupleType):
            result = ir.Constant(target_llvm, None)
            for index, target_element in enumerate(target_type.elements):
                element = self._builder.extract_value(value, index, name="ternary_tuple_element")
                element = self._coerce_option_payload(element, target_element, source_type=source_type.elements[index])
                result = self._builder.insert_value(result, element, index, name="ternary_tuple_value")
            return result
        return value

    def _coerce_option_payload(
        self, value: ir.Value, target_type: object, node: ASTNode | None = None, source_type: object | None = None
    ) -> ir.Value:
        target_llvm = self._llvm_type(target_type)
        if value.type == target_llvm:
            return value
        if isinstance(source_type, ResultType) and isinstance(target_type, ResultType):
            return self._coerce_result_value(value, source_type, target_type)
        if isinstance(target_type, OptionType):
            if source_type == NONE:
                return ir.Constant(target_llvm, None)
            if isinstance(source_type, OptionType):
                return self._coerce_option_value(value, source_type, target_type)
            payload = self._coerce_option_payload(value, target_type.inner, source_type=source_type)
            option = ir.Constant(target_llvm, None)
            option = self._builder.insert_value(option, ir.Constant(ir.IntType(1), 1), 0, name="option_present")
            return self._builder.insert_value(option, payload, 1, name="option_payload")
        if isinstance(source_type, TupleType) and isinstance(target_type, TupleType):
            result = ir.Constant(target_llvm, None)
            for index, target_element in enumerate(target_type.elements):
                element = self._builder.extract_value(value, index, name="option_tuple_element")
                element = self._coerce_option_payload(element, target_element, source_type=source_type.elements[index])
                result = self._builder.insert_value(result, element, index, name="option_tuple_value")
            return result
        if isinstance(target_llvm, ir.IntType) and isinstance(value.type, ir.IntType):
            if value.type.width >= target_llvm.width:
                return value
            extension = "zext" if source_type == BYTE else "sext"
            return getattr(self._builder, extension)(value, target_llvm, name="option_promoted_integer")
        if isinstance(target_llvm, (ir.FloatType, ir.DoubleType)):
            if isinstance(value.type, ir.IntType):
                conversion = "uitofp" if source_type == BYTE else "sitofp"
                return getattr(self._builder, conversion)(value, target_llvm, name="option_promoted_float")
            if isinstance(value.type, ir.FloatType) and isinstance(target_llvm, ir.DoubleType):
                return self._builder.fpext(value, target_llvm, name="option_promoted_float")
        if target_type == COMPLEX and not isinstance(value.type, ir.PointerType):
            if isinstance(value.type, ir.IntType):
                conversion = "uitofp" if source_type == BYTE else "sitofp"
                component = getattr(self._builder, conversion)(value, ir.DoubleType(), name="option_complex_real")
            elif isinstance(value.type, ir.FloatType):
                component = self._builder.fpext(value, ir.DoubleType(), name="option_complex_real")
            elif isinstance(value.type, ir.DoubleType):
                component = value
            else:
                return value
            complex_value = ir.Constant(self._complex_type, None)
            complex_value = self._builder.insert_value(complex_value, component, 0, name="option_complex_real_value")
            complex_value = self._builder.insert_value(
                complex_value, ir.Constant(ir.DoubleType(), 0.0), 1, name="option_complex_imaginary"
            )
            slot = self._entry_alloca(self._complex_type, "option_complex_payload")
            self._builder.store(complex_value, slot)
            return slot
        if isinstance(value.type, ir.PointerType) and isinstance(target_llvm, ir.PointerType):
            return self._builder.bitcast(value, target_llvm, name="option_payload_cast")
        return value

    def _coerce_option_value(self, value: ir.Value, source_type: OptionType, target_type: OptionType) -> ir.Value:
        payload = self._builder.extract_value(value, 1, name="option_source_payload")
        if isinstance(source_type.inner, OptionType) and isinstance(target_type.inner, OptionType):
            payload = self._coerce_option_value(payload, source_type.inner, target_type.inner)
        elif isinstance(target_type.inner, OptionType):
            payload = self._coerce_option_payload(payload, target_type.inner.inner, source_type=source_type.inner)
            inner_option = ir.Constant(self._llvm_type(target_type.inner), None)
            inner_option = self._builder.insert_value(
                inner_option, ir.Constant(ir.IntType(1), 1), 0, name="nested_option_present"
            )
            payload = self._builder.insert_value(inner_option, payload, 1, name="nested_option_payload")
        else:
            payload = self._coerce_option_payload(payload, target_type.inner, source_type=source_type.inner)
        option = ir.Constant(self._llvm_type(target_type), None)
        present = self._builder.extract_value(value, 0, name="option_source_present")
        option = self._builder.insert_value(option, present, 0, name="option_present")
        return self._builder.insert_value(option, payload, 1, name="option_payload")

    @staticmethod
    def _integer_literal_value(node: ASTNode) -> int:
        if node.type == ASTType.BYTE_LITERAL:
            decoded = ast.literal_eval(f"b'{node.value}'")
            if not isinstance(decoded, bytes) or len(decoded) != 1:
                raise ValueError("byte literal must decode to exactly one byte")
            return decoded[0]
        return decode_integer_literal(str(node.value))

    def _promote_integer_operand(self, value: ir.Value, node: ASTNode, target: ir.IntType) -> ir.Value:
        if not isinstance(value.type, ir.IntType) or value.type.width >= target.width:
            return value
        source_type = self._analysis["node_types"].get(id(node))
        extension = "zext" if source_type == BYTE else "sext"
        return getattr(self._builder, extension)(value, target, name="promoted_integer")

    def _promote_float_operand(self, value: ir.Value, node: ASTNode, target: ir.Type) -> ir.Value:
        if isinstance(value.type, ir.IntType):
            source_type = self._analysis["node_types"].get(id(node))
            conversion = "uitofp" if source_type == BYTE else "sitofp"
            return getattr(self._builder, conversion)(value, target, name="promoted_float")
        if isinstance(value.type, ir.FloatType) and isinstance(target, ir.DoubleType):
            return self._builder.fpext(value, target, name="promoted_float")
        return value

    def _promote_to_complex(self, value: ir.Value, node: ASTNode) -> ir.Value:
        component = self._promote_float_operand(value, node, ir.DoubleType())
        complex_type = self._complex_type
        result = ir.Constant(complex_type, None)
        result = self._builder.insert_value(result, component, 0, name="complex_real")
        result = self._builder.insert_value(result, ir.Constant(ir.DoubleType(), 0.0), 1, name="complex_imag")
        slot = self._entry_alloca(complex_type, "complex_promoted")
        self._builder.store(result, slot)
        return slot

    def _emit_empty_class_instance(
        self, class_name: str, llvm_type: ir.Type, substitutions: dict[str, object] | None = None
    ) -> ir.Value:
        """Allocate and initialize an empty class instance."""
        malloc_type = ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(64),))
        malloc = self.module.globals.get("malloc") or ir.Function(self.module, malloc_type, name="malloc")
        class_size = self._builder.ptrtoint(
            self._builder.gep(ir.Constant(llvm_type, None), [ir.Constant(ir.IntType(32), 1)]), ir.IntType(64)
        )
        raw = self._builder.call(malloc, (class_size,), name="class_alloc")
        instance = self._builder.bitcast(raw, llvm_type, name="class")
        refcount = self._builder.gep(
            instance, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)], inbounds=True
        )
        self._builder.store(ir.Constant(ir.IntType(64), 1), refcount)
        vtable_pointer = self._builder.gep(
            instance, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1)], inbounds=True
        )
        self._builder.store(self._vtable_globals[class_name], vtable_pointer)
        class_id = self.module.globals.get("sigil_class_new_id") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(64), ()), name="sigil_class_new_id"
        )
        self._builder.store(
            self._builder.call(class_id, ()),
            self._builder.gep(
                instance, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)], inbounds=True
            ),
        )
        previous_substitutions = self._type_substitutions
        self._type_substitutions = substitutions or {}
        try:
            for field_name, field_type in self._class_field_types[class_name].items():
                default = self._class_defaults.get(class_name, {}).get(field_name)
                if default is None and not isinstance(field_type, OptionType):
                    raise self._error(f"Class '{class_name}' has required field '{field_name}' but no constructor")
                field_pointer = self._builder.gep(
                    instance,
                    [
                        ir.Constant(ir.IntType(32), 0),
                        ir.Constant(ir.IntType(32), self._class_fields[class_name][field_name] + 3),
                    ],
                    inbounds=True,
                )
                default_node = default or ASTNode(type=ASTType.NONE_LITERAL, value=None, token=None)
                value = self._emit_expression(default_node, field_type)
                value, _ = self._retype_junction_value(default_node, value, field_type)
                if self._type_ops_contains_complex(field_type):
                    source = value
                    value = self._acquire_value(value, field_type)  # type: ignore[attr-defined]
                    if self._is_raw_typeops_literal(default_node):
                        self._release_raw_typeops_argument(default_node, source, field_type)
                else:
                    self._forget_expression_temporary(value)  # type: ignore[attr-defined]
                self._builder.store(value, field_pointer)
        finally:
            self._type_substitutions = previous_substitutions
        return instance
