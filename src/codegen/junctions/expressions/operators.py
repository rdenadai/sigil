"""Lower junction operators and expressions with junction conditions."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import (
    BOOL,
    BYTE,
    COMPLEX,
    FunctionType,
    NONE,
    OptionType,
    JunctionType,
    SemanticType,
    TupleType,
)
from src.codegen.junctions.expressions.storage import JunctionStorageCodegenMixin
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType


class JunctionOperatorCodegenMixin(JunctionStorageCodegenMixin):
    def _emit_distributed_unary(self, node: ASTNode, operand_type: JunctionType) -> ir.Value:
        result_type = self._node_semantic_type(node)
        if not isinstance(result_type, JunctionType):
            raise self._error("Distributed unary operation has no junction result type")
        operand_node = node.children[0]
        operand = self._emit_expression(operand_node, operand_type)
        pointer = ir.IntType(8).as_pointer()
        case_type = self.module.context.get_identified_type("sigil.junction_unary_case")
        if case_type.is_opaque:
            case_type.set_body(pointer, pointer, pointer, pointer, pointer)
        cases = self._entry_alloca(ir.ArrayType(case_type, len(operand_type.members)), "junction_unary_cases")
        for index, (member_type, output_type) in enumerate(zip(operand_type.members, result_type.members, strict=True)):
            callback = self._emit_junction_unary_callback(node, member_type, output_type)
            printer = self._junction_print_callback(output_type)
            fields = (
                self._emit_string(str(member_type)),
                self._junction_type_ops_descriptor(output_type).bitcast(pointer),
                self._emit_string(str(output_type)),
                printer.bitcast(pointer) if printer is not None else ir.Constant(pointer, None),
                callback.bitcast(pointer),
            )
            entry = ir.Constant(case_type, None)
            for field_index, value in enumerate(fields):
                entry = self._builder.insert_value(entry, value, field_index)
            entry_pointer = self._builder.gep(
                cases, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
            )
            self._builder.store(entry, entry_pointer)
        runtime = self.module.globals.get("sigil_junction_map_unary") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer, ir.IntType(8), pointer, ir.IntType(64))),
            name="sigil_junction_map_unary",
        )
        result = self._builder.call(
            runtime,
            (
                operand,
                ir.Constant(ir.IntType(8), int(result_type.mode == "all")),
                self._void_pointer(cases),
                ir.Constant(ir.IntType(64), len(operand_type.members)),
            ),
            name="junction_unary_result",
        )
        if not self._operand_is_borrowed(operand_node) or self._junction_member_expression_owned(operand_node):
            self._release_managed(operand, operand_type)
        return result

    def _emit_junction_postfix(self, node: ASTNode, operand_type: JunctionType) -> ir.Value:
        target = node.children[0]
        if target.type == ASTType.CLASS_MEMBER_ACCESS and not target.metadata.get("module_member"):
            old_value = self._read_assignable(target)
            self._retain_managed(old_value, operand_type)
            new_value = self._emit_distributed_unary(node, operand_type)
            receiver_type = self._local_semantic_types.get(str(target.value))
            if receiver_type is None:
                capture = self._active_captures.get(str(target.value))
                receiver_type = capture[1] if capture is not None else None
            self._write_assignable(target, new_value, operand_type)
            if self._protocol_value_type(receiver_type):
                self._release_managed(new_value, operand_type)
            else:
                self._release_managed(old_value, operand_type)
            return old_value
        if target.metadata.get("module_member"):
            name = target.metadata["codegen_name"]
            slot = self.module.globals.get(name)
            if not isinstance(slot, ir.GlobalVariable):
                slot = ir.GlobalVariable(self.module, self._llvm_type(operand_type), name=name)
        else:
            slot = self._junction_receiver_slot(str(target.value))
        if slot is None:
            raise self._error("Postfix junction target has no mutable binding")
        old_value = self._builder.load(slot, name="junction_postfix_old")
        self._retain_managed(old_value, operand_type)
        new_value = self._emit_distributed_unary(node, operand_type)
        self._builder.store(new_value, slot)
        self._release_managed(old_value, operand_type)
        return old_value

    def _emit_junction_unary_callback(
        self, expression: ASTNode, operand_type: SemanticType, result_type: SemanticType
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_unary_callback_index", 0)
        self._junction_unary_callback_index = index + 1
        function = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, pointer)),
            name=self._module_symbol_name(f".sigil.junction.unary.{index}"),
        )
        state_names = (
            "_builder",
            "_locals",
            "_local_semantic_types",
            "_type_substitutions",
            "_is_constructor",
            "_is_main",
            "_current_return_type",
            "_current_class",
            "_loop_targets",
            "_list_locals",
            "_set_locals",
            "_map_locals",
            "_class_locals",
            "_option_locals",
            "_expression_temporaries",
            "_closure_locals",
        )
        previous = {name: getattr(self, name, None) for name in state_names}
        previous_synthetic = self._synthetic_node_types
        analysis_types = self._analysis["node_types"]
        operand_node = ASTNode(type=ASTType.IDENTIFIER, value="__junction_operand", token=expression.token)
        operation = ASTNode(
            type=ASTType.UNARY_EXPRESSION, value=expression.value, children=[operand_node], token=expression.token
        )
        previous_types = {id(item): analysis_types.get(id(item)) for item in (operand_node, operation)}
        try:
            self._builder = ir.IRBuilder(function.append_basic_block("entry"))
            self._locals = {
                "__junction_operand": self._builder.bitcast(
                    function.args[0], self._llvm_type(operand_type).as_pointer()
                )
            }
            self._local_semantic_types = {"__junction_operand": operand_type}
            self._type_substitutions = {}
            self._is_constructor = False
            self._is_main = False
            self.__dict__["_current_return_type"] = NONE
            self.__dict__["_current_class"] = None
            self._loop_targets = []
            self._list_locals = []
            self._set_locals = []
            self._map_locals = []
            self._class_locals = []
            self._option_locals = []
            self._expression_temporaries = []
            self._closure_locals = {}
            self._synthetic_node_types = {
                **previous_synthetic,
                self._keep_synthetic_node(operand_node): operand_type,  # type: ignore[attr-defined]
                self._keep_synthetic_node(operation): result_type,  # type: ignore[attr-defined]
            }
            analysis_types[id(operand_node)] = operand_type
            analysis_types[id(operation)] = result_type
            if expression.value in {TokenOperator.INCREMENT, TokenOperator.DECREMENT}:
                if isinstance(operand_type, JunctionType):
                    value = self._emit_distributed_unary(operation, operand_type)
                else:
                    old = self._builder.load(self._locals["__junction_operand"])
                    add = expression.value == TokenOperator.INCREMENT
                    if operand_type == COMPLEX:
                        one = ir.Constant(
                            self._complex_type,
                            [ir.Constant(ir.DoubleType(), 1.0), ir.Constant(ir.DoubleType(), 0.0)],
                        )
                        one_slot = self._builder.alloca(self._complex_type, name="junction_postfix_one")
                        self._builder.store(one, one_slot)
                        value = self._emit_complex_binary("+" if add else "-", old, one_slot)
                    elif isinstance(old.type, ir.IntType):
                        value = self._checked_integer_operation(
                            "+" if add else "-", old, ir.Constant(old.type, 1), signed=operand_type != BYTE
                        )
                    else:
                        operation = self._builder.fadd if add else self._builder.fsub
                        value = operation(old, ir.Constant(old.type, 1.0), name="junction_postfix_new")
            else:
                value = self._emit_expression(operation, result_type)
            if self._type_ops_contains_complex(result_type):
                value = self._acquire_value(value, result_type)  # type: ignore[attr-defined]
            destination = self._builder.bitcast(function.args[1], self._llvm_type(result_type).as_pointer())
            self._builder.store(value, destination)
            self._builder.ret_void()
        finally:
            self._synthetic_node_types = previous_synthetic
            for node_id, previous_type in previous_types.items():
                if previous_type is None:
                    analysis_types.pop(node_id, None)
                else:
                    analysis_types[node_id] = previous_type
            for name, value in previous.items():
                if value is None:
                    self.__dict__.pop(name, None)
                else:
                    setattr(self, name, value)
        return function

    def _emit_ternary_expression(self, node: ASTNode, semantic_type: object) -> ir.Value:
        condition = self._emit_expression(node.children[0], BOOL)
        function = self._builder.function
        then_block = function.append_basic_block("ternary_then")
        else_block = function.append_basic_block("ternary_else")
        merge_block = function.append_basic_block("ternary_merge")
        self._builder.cbranch(condition, then_block, else_block)

        wraps_arms = isinstance(semantic_type, OptionType) or self._protocol_value_type(semantic_type)  # type: ignore[attr-defined]
        branch_type = semantic_type if wraps_arms else None
        previous_temporaries = len(getattr(self, "_expression_temporaries", ()))
        self._builder.position_at_end(then_block)
        true_node = node.children[1]
        true_value = self._emit_expression(true_node, branch_type)
        true_owned = bool(true_node.metadata.get("owned_typeops_result"))
        if true_owned:
            self._forget_expression_temporary(true_value)
        true_value, true_retyped = self._retype_junction_value(true_node, true_value, semantic_type)
        true_value = self._coerce_ternary_value(true_value, true_node, semantic_type)
        if self._type_ops_contains_complex(semantic_type):
            if not true_owned:
                original = true_value
                true_value = self._acquire_value(true_value, semantic_type)  # type: ignore[attr-defined]
                if self._is_raw_typeops_literal(true_node):  # type: ignore[attr-defined]
                    self._release_raw_typeops_argument(true_node, original, semantic_type)  # type: ignore[attr-defined]
                    getattr(self, "_pending_tuple_owners", {}).pop(id(true_node), None)
        elif not true_retyped and self._junction_expression_is_borrowed(true_node):
            self._retain_managed(true_value, semantic_type)
        for temporary, temporary_type in reversed(getattr(self, "_expression_temporaries", ())[previous_temporaries:]):
            self._release_expression_temporary(temporary, temporary_type)
        true_exit = self._builder.block
        self._builder.branch(merge_block)

        self._builder.position_at_end(else_block)
        false_node = node.children[2]
        false_value = self._emit_expression(false_node, branch_type)
        false_owned = bool(false_node.metadata.get("owned_typeops_result"))
        if false_owned:
            self._forget_expression_temporary(false_value)
        false_value, false_retyped = self._retype_junction_value(false_node, false_value, semantic_type)
        false_value = self._coerce_ternary_value(false_value, false_node, semantic_type)
        if self._type_ops_contains_complex(semantic_type):
            if not false_owned:
                original = false_value
                false_value = self._acquire_value(false_value, semantic_type)  # type: ignore[attr-defined]
                if self._is_raw_typeops_literal(false_node):  # type: ignore[attr-defined]
                    self._release_raw_typeops_argument(false_node, original, semantic_type)  # type: ignore[attr-defined]
                    getattr(self, "_pending_tuple_owners", {}).pop(id(false_node), None)
        elif not false_retyped and self._junction_expression_is_borrowed(false_node):
            self._retain_managed(false_value, semantic_type)
        for temporary, temporary_type in reversed(getattr(self, "_expression_temporaries", ())[previous_temporaries:]):
            self._release_expression_temporary(temporary, temporary_type)
        false_exit = self._builder.block
        self._builder.branch(merge_block)

        self._builder.position_at_end(merge_block)
        result = self._builder.phi(self._llvm_type(semantic_type), name="ternary_value")
        result.add_incoming(true_value, true_exit)
        result.add_incoming(false_value, false_exit)
        if self._type_ops_contains_complex(semantic_type):
            node.metadata["owned_typeops_result"] = True
            self._track_expression_temporary(result, semantic_type)
        else:
            node.metadata.pop("owned_typeops_result", None)
        return result

    def _emit_distributed_binary(self, node: ASTNode, left_type, right_type) -> ir.Value:
        result_type = self._node_semantic_type(node)
        if not isinstance(result_type, JunctionType):
            raise self._error("Distributed operation has no junction result type")
        left_node, right_node = node.children
        left_value = self._emit_expression(left_node, left_type)
        if self._junction_expression_is_borrowed(left_node):
            self._retain_managed(left_value, left_type)
        right_value = self._emit_expression(right_node, right_type)
        left_is_junction = isinstance(left_type, JunctionType)
        right_is_junction = isinstance(right_type, JunctionType)
        mode = result_type.mode
        left_owned = True
        right_owned = not self._junction_expression_is_borrowed(right_node)
        if not left_is_junction:
            left_value = self._emit_junction_values(mode, [(left_value, left_type, left_owned)], share=True)
            left_owned = True
        if not right_is_junction:
            right_value = self._emit_junction_values(mode, [(right_value, right_type, right_owned)], share=True)
            right_owned = True

        left_members = left_type.members if left_is_junction else (left_type,)
        right_members = right_type.members if right_is_junction else (right_type,)
        combinations = [(left, right) for left in left_members for right in right_members]
        if len(combinations) != len(result_type.members):
            raise self._error("Distributed operation has inconsistent result member types")

        pointer = ir.IntType(8).as_pointer()
        case_type = self.module.context.get_identified_type("sigil.junction_binary_case")
        if case_type.is_opaque:
            case_type.set_body(pointer, pointer, pointer, pointer, pointer, pointer)
        cases_type = ir.ArrayType(case_type, len(combinations))
        cases = self._entry_alloca(cases_type, "junction_binary_cases")
        calls = node.metadata.get("container_call")
        for index, ((left_member, right_member), output_type) in enumerate(
            zip(combinations, result_type.members, strict=True)
        ):
            callback = self._emit_junction_binary_callback(
                node, left_member, right_member, output_type, calls[index] if calls else None
            )
            descriptor = self._junction_type_ops_descriptor(output_type)
            printer = self._junction_print_callback(output_type)
            values = (
                self._emit_string(str(left_member)),
                self._emit_string(str(right_member)),
                descriptor.bitcast(pointer),
                self._emit_string(str(output_type)),
                printer.bitcast(pointer) if printer is not None else ir.Constant(pointer, None),
                callback.bitcast(pointer),
            )
            entry = ir.Constant(case_type, None)
            for field_index, value in enumerate(values):
                entry = self._builder.insert_value(entry, value, field_index)
            entry_pointer = self._builder.gep(
                cases,
                [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)],
                inbounds=True,
            )
            self._builder.store(entry, entry_pointer)

        runtime = self.module.globals.get("sigil_junction_map_binary") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer, pointer, ir.IntType(8), pointer, ir.IntType(64))),
            name="sigil_junction_map_binary",
        )
        mapped = self._builder.call(
            runtime,
            (
                left_value,
                right_value,
                ir.Constant(ir.IntType(8), int(mode == "all")),
                self._void_pointer(cases),
                ir.Constant(ir.IntType(64), len(combinations)),
            ),
            name="junction_binary_result",
        )
        if left_owned:
            self._release_managed(left_value, JunctionType(mode, left_members))
        if right_owned:
            self._release_managed(right_value, JunctionType(mode, right_members))
        return mapped

    def _emit_junction_binary_callback(
        self,
        expression: ASTNode,
        left_type: SemanticType,
        right_type: SemanticType,
        result_type: SemanticType,
        container_call: Any,
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_binary_callback_index", 0)
        self._junction_binary_callback_index = index + 1
        function = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, pointer, pointer)),
            name=self._module_symbol_name(f".sigil.junction.binary.{index}"),
        )
        state_names = (
            "_builder",
            "_locals",
            "_local_semantic_types",
            "_type_substitutions",
            "_is_constructor",
            "_is_main",
            "_current_return_type",
            "_current_class",
            "_loop_targets",
            "_list_locals",
            "_set_locals",
            "_map_locals",
            "_class_locals",
            "_option_locals",
            "_expression_temporaries",
            "_closure_locals",
        )
        previous = {name: getattr(self, name, None) for name in state_names}
        previous_synthetic = self._synthetic_node_types
        analysis_types = self._analysis["node_types"]
        left_node = ASTNode(type=ASTType.IDENTIFIER, value="__junction_left", token=expression.token)
        right_node = ASTNode(type=ASTType.IDENTIFIER, value="__junction_right", token=expression.token)
        operation_value = expression.value
        if expression.type == ASTType.LOGICAL_EXPRESSION:
            operator = expression.value[1] if isinstance(expression.value, list) else expression.value
            operation_value = str(getattr(operator, "value", operator)).lower()
        operation = ASTNode(type=expression.type, value=operation_value, children=[left_node, right_node])
        if container_call is not None:
            operation.metadata["container_call"] = container_call
        previous_analysis_types = {
            id(item): analysis_types.get(id(item)) for item in (left_node, right_node, operation)
        }
        try:
            self._builder = ir.IRBuilder(function.append_basic_block("entry"))
            self._locals = {
                # None has no storage of its own; its member is one unused byte.
                name: self._builder.bitcast(slot, pointer if kind == NONE else self._llvm_type(kind).as_pointer())
                for name, slot, kind in (
                    ("__junction_left", function.args[0], left_type),
                    ("__junction_right", function.args[1], right_type),
                )
            }
            self._local_semantic_types = {"__junction_left": left_type, "__junction_right": right_type}
            if container_call is None:  # The nodes of the call have the types of a generic body.
                self._type_substitutions = {}
            self._is_constructor = False
            self._is_main = False
            self.__dict__["_current_return_type"] = NONE
            self.__dict__["_current_class"] = None
            self._loop_targets = []
            self._list_locals = []
            self._set_locals = []
            self._map_locals = []
            self._class_locals = []
            self._option_locals = []
            self._expression_temporaries = []
            self._closure_locals = {}
            self._synthetic_node_types = {
                **previous_synthetic,
                self._keep_synthetic_node(left_node): left_type,  # type: ignore[attr-defined]
                self._keep_synthetic_node(right_node): right_type,  # type: ignore[attr-defined]
                self._keep_synthetic_node(operation): result_type,  # type: ignore[attr-defined]
            }
            analysis_types[id(left_node)] = left_type
            analysis_types[id(right_node)] = right_type
            analysis_types[id(operation)] = result_type
            if (
                isinstance(left_type, (TupleType, FunctionType))
                and left_type == right_type
                and expression.value in {TokenOperator.EQUAL_EQUAL, TokenOperator.NOT_EQUAL}
            ):
                left = self._builder.load(self._locals["__junction_left"])
                right = self._builder.load(self._locals["__junction_right"])
                equal = self._emit_typeops_equality(left, right, left_type)
                value = self._builder.not_(equal) if expression.value == TokenOperator.NOT_EQUAL else equal
            else:
                value = self._emit_expression(operation, result_type)
            if self._type_ops_contains_complex(result_type):
                value = self._acquire_value(value, result_type)  # type: ignore[attr-defined]
            destination = self._builder.bitcast(function.args[2], self._llvm_type(result_type).as_pointer())
            self._builder.store(value, destination)
            self._builder.ret_void()
        finally:
            self._synthetic_node_types = previous_synthetic
            for item_id, previous_type in previous_analysis_types.items():
                if previous_type is None:
                    analysis_types.pop(item_id, None)
                else:
                    analysis_types[item_id] = previous_type
            for name, value in previous.items():
                if value is None:
                    self.__dict__.pop(name, None)
                else:
                    setattr(self, name, value)
        return function
