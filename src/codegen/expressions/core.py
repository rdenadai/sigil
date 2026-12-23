"""Expression lowering mixin."""

from __future__ import annotations

import ast

from llvmlite import ir

from src.codegen.ffi import compiler_c_function
from src.analyzer.types import (
    BOOL,
    ArrayType,
    BYTE,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    ClassType,
    CollectionType,
    GenericType,
    RecordType,
    MapType,
    OptionType,
    ResultType,
    SemanticType,
    STRING,
    TupleType,
    UnionType,
)
from src.analyzer.unary_ternary import signed_integer_literal
from src.lexer.token import TokenKeyword, TokenOperator
from src.parser.schema import ASTNode, ASTType
from src.lexer.scanners import decode_char_literal, decode_integer_literal
from src.analyzer.expressions.comparisons import comparison_union
from src.codegen.expressions.comparisons import compare_strings, emit_union_equality
from src.codegen.expressions.lowering.calls import emit_identifier, emit_named_call, emit_pipe
from src.codegen.expressions.lowering.effects import emit_handle
from src.codegen.expressions.lowering.operators import emit_binary, emit_logical
from src.codegen.expressions.lowering.values import (
    emit_builtin_spread,
    emit_complex_literal,
    emit_custom_numeric_literal,
    emit_option,
    emit_range,
    emit_tuple_literal,
    emit_union,
)

_WIDENING_SCALARS = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64}


class CoreCodegenMixin:
    _default_values: dict[str, ir.Value]
    _expression_temporaries: list[tuple[ir.Value, SemanticType]]
    _type_substitutions: dict[str, SemanticType]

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

    def _converts_returned_value(self, node: ASTNode, returns: object | None) -> bool:
        """Whether the value of a return, or the body of a lambda, is built in the type it returns."""
        return bool(
            node.type == ASTType.MATCH_EXPRESSION
            or returns == BOOL
            or isinstance(returns, (ArrayType, OptionType, ResultType, UnionType))
            or self._protocol_value_type(returns)  # type: ignore[attr-defined]
        )

    def _upcast_class(self, value: ir.Value, expected_type: object | None) -> ir.Value:
        """Point a subclass instance at the base class layout that receives it."""
        if not isinstance(expected_type, (ClassType, GenericType)) or not isinstance(value.type, ir.PointerType):
            return value
        target = self._llvm_type(expected_type)  # type: ignore[attr-defined]
        if value.type == target or not isinstance(target, ir.PointerType):
            return value
        return self._builder.bitcast(value, target, name="base_instance")  # type: ignore[attr-defined]

    def _emit_expression(self, node: ASTNode, expected_type: object | None = None) -> ir.Value:
        """Emit LLVM for an expression node."""
        if node.type == ASTType.PERFORM_EXPRESSION and node is getattr(self, "_active_effect_node", None):
            return self._active_effect_value
        if node.type == ASTType.PERFORM_EXPRESSION and getattr(self, "_active_effect_handler", None) is not None:
            return self._emit_deep_perform(node, self._active_effect_handler)
        if "c_callback" in node.metadata:
            return self._emit_c_callback(node)  # type: ignore[attr-defined]
        if node.type == ASTType.HANDLE_EXPRESSION:
            return self._emit_task_scope(node, lambda: emit_handle(self, node, expected_type))  # type: ignore[attr-defined]
        if "cps_option_part" in node.metadata:
            # A clause reads whether its option local is present, or its payload; the node is never in source.
            option = self._builder.load(self._locals[str(node.value)])  # type: ignore[attr-defined]
            return self._builder.extract_value(option, node.metadata["cps_option_part"])  # type: ignore[attr-defined]
        if expected_type is not None and self._type_substitutions:  # type: ignore[has-type]
            expected_type = self._substitute_type(expected_type, self._type_substitutions)  # type: ignore[attr-defined,has-type]
        if node.type == ASTType.CUSTOM_NUMERIC_LITERAL:
            return emit_custom_numeric_literal(self, node, expected_type)
        if node.type == ASTType.MATCH_EXPRESSION:
            return self._emit_match_expression(node, expected_type)
        if node.type == ASTType.PIPE_EXPRESSION:
            return emit_pipe(self, node, expected_type)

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
            return emit_option(self, node, semantic_type, actual_type, llvm_type)
        if isinstance(semantic_type, UnionType) and actual_type != semantic_type:
            return emit_union(self, node, semantic_type, llvm_type)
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
            return emit_complex_literal(self, node)
        if node.type == ASTType.STRING_LITERAL:
            return self._emit_string_value(str(node.value))
        if node.type == ASTType.SPREAD_EXPRESSION and "builtin_spread_type" in node.metadata:
            return emit_builtin_spread(self, node)
        if node.type == ASTType.RANGE_EXPRESSION:
            return emit_range(self, node, semantic_type)
        if node.type == ASTType.STRING_TEMPLATE:
            return self._emit_string_template(node)
        if node.type == ASTType.RECORD_LITERAL:
            return self._emit_record_literal(node, semantic_type)
        if node.type == ASTType.TUPLE_LITERAL:
            return emit_tuple_literal(self, node, semantic_type, llvm_type)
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
            value = emit_identifier(self, node, semantic_type)
            # An inherited generic method is emitted again for each subclass, where `self` is the subclass.
            return self._upcast_class(value, actual_type) if node.value == "self" else value
        if node.type == ASTType.CALL_EXPRESSION and "task_builtin" in node.metadata:
            return self._emit_task_builtin(node)  # type: ignore[attr-defined]
        if node.type == ASTType.CALL_EXPRESSION:
            return emit_named_call(self, node, expected_type, semantic_type, llvm_type)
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
        if node.type == ASTType.AWAIT_EXPRESSION:
            return self._emit_await(node)  # type: ignore[attr-defined]
        if node.type == ASTType.CLASS_MEMBER_ACCESS:
            return self._emit_member_access(node)
        if node.type == ASTType.ASSIGNMENT_EXPRESSION:
            return self._emit_assignment(node)
        if node.type == ASTType.CHAINED_COMPARISON_EXPRESSION:
            return self._emit_chained_comparison_expression(node)
        if node.type == ASTType.LOGICAL_EXPRESSION:
            return emit_logical(self, node)
        if node.type == ASTType.BINARY_EXPRESSION:
            return emit_binary(self, node, llvm_type)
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
        left = self._emit_compared_operand(left_node)
        last_comparison = None
        last_predecessor = None

        for index, operator in enumerate(operators):
            right_node = operands[index + 1]
            right = self._emit_compared_operand(right_node)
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

    def _emit_compared_operand(self, node: ASTNode) -> ir.Value:
        """Emit an operand; a string keeps a reference of its own until its last comparison."""
        value = self._emit_expression(node)
        if self._node_semantic_type(node) == STRING:
            value = self._own_expression_result(node, value, STRING)  # type: ignore[attr-defined]
            self._track_expression_temporary(value, STRING)  # type: ignore[attr-defined]
        return value

    def _emit_comparison(self, node: ASTNode, left: ir.Value, right: ir.Value, operator: str) -> ir.Value:
        comparisons = {"==": "==", "!=": "!=", "<": "<", "<=": "<=", ">": ">", ">=": ">="}
        predicate = comparisons.get(operator)
        if predicate is None:
            raise self._error(f"Unsupported logical operator '{operator}'")
        # A call that returns None has no value; compare its i8 placeholder.
        if isinstance(left.type, ir.VoidType):
            left = ir.Constant(ir.IntType(8), 0)
        if isinstance(right.type, ir.VoidType):
            right = ir.Constant(ir.IntType(8), 0)
        left_semantic_type = self._node_semantic_type(node.children[0])
        right_semantic_type = self._node_semantic_type(node.children[1])
        union = comparison_union(left_semantic_type, right_semantic_type) if operator in {"==", "!="} else None
        if union is None and operator in {"==", "!="} and COMPLEX in {left_semantic_type, right_semantic_type}:
            if not self._is_complex_value(left):
                left = self._promote_to_complex(left, node.children[0])
            if not self._is_complex_value(right):
                right = self._promote_to_complex(right, node.children[1])
        if union is None and isinstance(left.type, (ir.FloatType, ir.DoubleType)):
            # NaN differs from every number and from itself.
            compare = self._builder.fcmp_unordered if operator == "!=" else self._builder.fcmp_ordered
            return compare(predicate, left, right, name="comparison")
        if operator in {"==", "!="}:
            if union is not None:
                result = emit_union_equality(self, node, left, right, union)  # type: ignore[arg-type]
                return self._builder.xor(result, ir.Constant(ir.IntType(1), 1)) if operator == "!=" else result  # type: ignore[attr-defined]
            record_type = left_semantic_type
            if (
                isinstance(record_type, RecordType)
                or (isinstance(record_type, GenericType) and isinstance(record_type.base, RecordType))
                or isinstance(record_type, OptionType)
                or isinstance(record_type, (ResultType, UnionType))
                or record_type == STRING
                or isinstance(record_type, ClassType)
                or (isinstance(record_type, GenericType) and isinstance(record_type.base, ClassType))
            ):
                result = self._emit_typeops_equality(left, right, record_type)
                if record_type == STRING or isinstance(record_type, UnionType):
                    for child, value in zip(node.children, (left, right), strict=True):
                        if child.metadata.get("owned_typeops_result") or not self._effect_value_is_borrowed(child):
                            self._release_expression_temporary(value, record_type)
                return (
                    self._builder.xor(result, ir.Constant(ir.IntType(1), 1), name="tagged_not_equal")
                    if operator == "!="
                    else result
                )
        if operator not in {"==", "!="} and left_semantic_type == STRING:
            return compare_strings(self, left, right, predicate)  # type: ignore[arg-type]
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
            self._synthetic_node_types[self._keep_synthetic_node(lowered)] = semantic_type  # type: ignore[attr-defined]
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
            result = self._builder.fneg(operand, name="negated")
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

    def _emit_super_constructor_call(self, node: ASTNode) -> ir.Value:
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
            previous_defaults = self._default_values
            self._default_values: dict[str, ir.Value] = dict(previous_defaults)
            placeholders = []
            for index, (argument, kind) in enumerate(
                zip(arguments, node.metadata.get("bound_argument_types", ()), strict=True)
            ):
                placeholder = ASTNode(type=ASTType.IDENTIFIER, value=f"$super_spread_{index}")
                self._analysis["node_types"][self._keep_synthetic_node(placeholder)] = kind  # type: ignore[attr-defined]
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
        # An omitted argument is left to the constructor that declares its default. This class may have
        # a parameter of the same name, whose value must not take its place.
        omitted = node.metadata.get("bound_argument_defaults", [False] * len(names))
        values = {
            name: value
            for name, value, default in zip(names, node.metadata.get("bound_arguments", ()), omitted, strict=False)
            if not default
        }
        left_out = {name for name, default in zip(names, omitted, strict=False) if default}
        inherited = {name: value for name, value in self._constructor_values.items() if name not in left_out}
        self._emit_constructor_chain(self._current_class, next_index, {**inherited, **values})
        return receiver

    def _emit_empty_class_instance(self, class_name: str, llvm_type: ir.Type) -> ir.Value:
        """Allocate and initialize an empty class instance."""
        malloc = compiler_c_function(self.module, "malloc")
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
                self._type_substitutions = self._default_bindings(class_name, field_name)  # type: ignore[attr-defined]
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
