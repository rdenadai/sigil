"""Lower junction expressions and compose specialized lowering mixins."""

from __future__ import annotations

from typing import Any

from llvmlite import ir

from src.analyzer.types import BOOL, BYTE, NONE, JunctionType, OptionType, ResultType, SemanticType, UnionType
from src.analyzer.walk import RECEIVERS
from src.codegen.junctions.expressions.narrowing import JunctionNarrowingCodegenMixin
from src.codegen.junctions.expressions.operators import JunctionOperatorCodegenMixin
from src.codegen.junctions.expressions.retyping import JunctionRetypeCodegenMixin
from src.codegen.junctions.expressions.writes import JunctionMemberWriteCodegenMixin
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType


class JunctionCodegenMixin(
    JunctionMemberWriteCodegenMixin,
    JunctionOperatorCodegenMixin,
    JunctionRetypeCodegenMixin,
    JunctionNarrowingCodegenMixin,
):
    def _emit_expression(self, node: ASTNode, expected_type: object | None = None) -> ir.Value:
        semantic_type = self._node_semantic_type(node)
        if expected_type == BOOL and isinstance(semantic_type, JunctionType):
            if not self._junction_contains_only_bools(semantic_type):
                raise self._error(f"Cannot collapse non-boolean junction '{semantic_type}' to bool")
            value = self._emit_expression(node)
            runtime = self.module.globals.get("sigil_junction_collapse_bool") or ir.Function(
                self.module,
                ir.FunctionType(ir.IntType(8), (ir.IntType(8).as_pointer(),)),
                name="sigil_junction_collapse_bool",
            )
            result = self._builder.call(runtime, (value,), name="junction_boolean_collapse")
            if node.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.ASSIGNMENT_EXPRESSION} or (
                self._junction_member_expression_owned(node) or self._member_access_returns_call(node)
            ):
                if node.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, semantic_type)  # type: ignore[attr-defined]
                    node.metadata.pop("owned_typeops_result", None)
                else:
                    self._release_managed(value, semantic_type)
            return self._builder.trunc(result, ir.IntType(1), name="junction_condition")
        if isinstance(expected_type, (OptionType, UnionType)) and semantic_type is not None:
            if self._substitute_type(semantic_type, self._type_substitutions) != expected_type:  # type: ignore[attr-defined]
                # The conversion emits this node again with the type of the payload.
                return super()._emit_expression(node, expected_type)
        if node.type == ASTType.JUNCTION_LITERAL:
            return self._emit_junction_literal(node)
        if node.type == ASTType.INDEX_EXPRESSION:
            return self._widen_scalar(node, self._emit_junction_index(node), expected_type)
        if node.type == ASTType.CLASS_MEMBER_ACCESS and node.metadata.get("scalar_temporary_receiver"):
            if self._emits_member_unconverted(node, expected_type):
                return super()._emit_expression(node, expected_type)
            return self._widen_scalar(
                node, self._emit_scalar_temporary_member_access(node, expected_type), expected_type
            )
        if node.type == ASTType.CLASS_MEMBER_ACCESS and node.metadata.get("junction_scalar_receiver_distributed"):
            return self._emit_scalar_receiver_distributed_method(node)
        if node.type == ASTType.CLASS_MEMBER_ACCESS and node.metadata.get("junction_member_plan"):
            if node.metadata.get("junction_receiver_expression") is not None:
                return self._emit_temporary_junction_member_access(node)
            return self._emit_junction_member_call(node)  # type: ignore[attr-defined]
        if node.type == ASTType.CLASS_MEMBER_ACCESS:
            distributed = self._emit_distributed_member_call(node)  # type: ignore[attr-defined]
            if distributed is not None:
                return distributed
        if node.type == ASTType.ASSIGNMENT_EXPRESSION and node.metadata.get("junction_member_write_plan"):
            return self._emit_assignment(node)
        if node.type == ASTType.CALL_EXPRESSION and any(node.metadata.get(key) is not None for key in RECEIVERS):
            return self._emit_indexed_junction_callable_call(node)
        if node.type == ASTType.CALL_EXPRESSION and node.metadata.get("junction_callable_receiver"):
            return self._emit_junction_callable_call(node)
        if node.type == ASTType.CALL_EXPRESSION and node.metadata.get("junction_distributed_arguments"):
            return self._emit_distributed_call(node)
        if node.type == ASTType.UNARY_EXPRESSION and node.children:
            operand_type = self._node_semantic_type(node.children[0])
            if isinstance(operand_type, JunctionType):
                if node.value in {TokenOperator.INCREMENT, TokenOperator.DECREMENT}:
                    return self._emit_junction_postfix(node, operand_type)
                return self._emit_distributed_unary(node, operand_type)
        if node.type in {ASTType.BINARY_EXPRESSION, ASTType.LOGICAL_EXPRESSION} and node.children:
            left_type = self._node_semantic_type(node.children[0])
            right_type = self._node_semantic_type(node.children[1])
            if isinstance(left_type, JunctionType) or isinstance(right_type, JunctionType):
                return self._emit_distributed_binary(node, left_type, right_type)
        value = super()._emit_expression(node, expected_type)
        return self._upcast_class(self._widen_scalar(node, value, expected_type), expected_type)  # type: ignore[attr-defined]

    def _emit_indexed_junction_callable_call(self, node: ASTNode) -> ir.Value:
        source_node = next(node.metadata[key] for key in RECEIVERS if key in node.metadata)
        source_type = self._node_semantic_type(source_node)
        source = self._emit_expression(source_node, source_type)
        index = getattr(self, "_junction_indexed_receiver_index", 0)
        self._junction_indexed_receiver_index = index + 1
        name = f".junction.indexed.receiver.{index}"
        original_name = node.value
        previous_slot = self._locals.get(name)
        previous_type = self._local_semantic_types.get(name)
        slot = self._entry_alloca(self._llvm_type(source_type), "indexed_callable_receiver")
        self._builder.store(source, slot)
        self._locals[name] = slot
        self._local_semantic_types[name] = source_type
        node.value = name
        owned = self._track_owned_receiver(source_node, source, source_type)
        try:
            result = self._emit_junction_callable_call(node)
        finally:
            node.value = original_name
            if previous_slot is None:
                self._locals.pop(name, None)
                self._local_semantic_types.pop(name, None)
            else:
                self._locals[name] = previous_slot
                self._local_semantic_types[name] = previous_type
        if owned:
            self._release_expression_temporary(source, source_type)  # type: ignore[attr-defined]
        return result

    def _emits_member_unconverted(self: Any, node: ASTNode, expected_type: object) -> bool:
        """Tell whether the conversion to the expected type emits this node again; that pass evaluates the receiver."""
        if self._protocol_value_type(expected_type):
            return True
        if not isinstance(expected_type, (OptionType, ResultType, UnionType)):
            return False
        actual_type = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
        if isinstance(expected_type, ResultType):
            return (
                isinstance(actual_type, ResultType)
                and actual_type != expected_type
                and not self._has_unknown(actual_type)
            )
        return actual_type != expected_type

    def _emit_scalar_temporary_member_access(self, node: ASTNode, expected_type: object) -> ir.Value:
        source_node = node.metadata["junction_receiver_expression"]
        source_type = self._node_semantic_type(source_node)
        temporary_start = len(getattr(self, "_expression_temporaries", ()))
        source = self._emit_expression(source_node, source_type)
        if owned := self._type_ops_contains_complex(source_type):  # type: ignore[attr-defined]
            # A complex literal lives in this frame, and the release below would free it.
            source = self._own_expression_result(source_node, source, source_type)  # type: ignore[attr-defined]
        name = str(node.value)
        previous_slot = self._locals.get(name)
        previous_type = self._local_semantic_types.get(name)
        slot = self._entry_alloca(self._llvm_type(source_type), "scalar_temporary_receiver")
        self._builder.store(source, slot)
        self._locals[name] = slot
        self._local_semantic_types[name] = source_type
        if owned:
            self._track_expression_temporary(source, source_type)  # type: ignore[attr-defined]
        else:
            self._track_owned_receiver(source_node, source, source_type)
        try:
            result = (
                self._emit_scalar_receiver_distributed_method(node)
                if node.metadata.get("junction_scalar_receiver_distributed")
                else super()._emit_expression(node, expected_type)
            )
        finally:
            if previous_slot is None:
                self._locals.pop(name, None)
                self._local_semantic_types.pop(name, None)
            else:
                self._locals[name] = previous_slot
                self._local_semantic_types[name] = previous_type
        if self._member_access_returns_call(node):
            # The result has its own reference, so the receiver does not have to live until the statement ends.
            for value, kind in reversed(getattr(self, "_expression_temporaries", [])[temporary_start:]):
                if value is not result:
                    self._release_expression_temporary(value, kind)  # type: ignore[attr-defined]
        return result

    def _track_owned_receiver(self: Any, node: ASTNode, value: ir.Value, semantic_type: SemanticType) -> bool:
        """Let an argument that leaves the expression, as `try` can, release a receiver that no variable holds."""
        if self._junction_expression_is_borrowed(node):
            return False
        if not any(tracked is value for tracked, _ in getattr(self, "_expression_temporaries", ())):
            self._track_expression_temporary(value, semantic_type)
        return True

    def _emit_temporary_junction_member_access(self, node: ASTNode) -> ir.Value:
        source_node = node.metadata["junction_receiver_expression"]
        source_type = self._node_semantic_type(source_node)
        if not isinstance(source_type, JunctionType):
            raise self._error("Temporary member receiver has no junction type")
        source = self._emit_expression(source_node, source_type)
        owned = self._track_owned_receiver(source_node, source, source_type)
        result = self._emit_junction_member_of(node, source, source_type)
        if owned:
            self._release_expression_temporary(source, source_type)  # type: ignore[attr-defined]
        return result

    def _emit_member_access(self, node, receiver_override=None, receiver_type_override=None, *args, **kwargs):  # type: ignore[no-untyped-def]
        if receiver_override is None or not node.metadata.get("junction_member_plan"):
            return super()._emit_member_access(node, receiver_override, receiver_type_override, *args, **kwargs)
        # The receiver is a field that holds a junction, so each of its members gives a part of a new junction.
        return self._emit_junction_member_of(node, receiver_override, receiver_type_override)

    def _emit_junction_member_of(self, node: ASTNode, source: ir.Value, source_type: JunctionType) -> ir.Value:
        """Read a member of a junction that no variable holds."""
        receiver_name = str(node.value)
        old_slot = self._locals.get(receiver_name)
        old_type = self._local_semantic_types.get(receiver_name)
        slot = self._entry_alloca(self._llvm_type(source_type), "junction_temporary_receiver")
        self._builder.store(source, slot)
        self._locals[receiver_name] = slot
        self._local_semantic_types[receiver_name] = source_type
        try:
            return self._emit_junction_member_call(node)  # type: ignore[attr-defined]
        finally:
            if old_slot is None:
                self._locals.pop(receiver_name, None)
                self._local_semantic_types.pop(receiver_name, None)
            else:
                self._locals[receiver_name] = old_slot
                self._local_semantic_types[receiver_name] = old_type

    def _emit_junction_index(self, node: ASTNode) -> ir.Value:
        if "junction_part" in node.metadata:
            return self._emit_junction_part(node)
        source_node, index_node = node.children
        source_type = self._node_semantic_type(source_node)
        if not isinstance(source_type, JunctionType):
            raise self._error("Junction index source has no junction type")
        source = self._emit_expression(source_node, source_type)
        if self._junction_expression_is_borrowed(source_node):
            self._retain_managed(source, source_type)
        self._track_expression_temporary(source, source_type)  # type: ignore[attr-defined]
        index_type = self._node_semantic_type(index_node)
        index = self._emit_expression(index_node, index_type)
        if index.type != ir.IntType(64):
            index = (
                self._builder.zext(index, ir.IntType(64), name="junction_index")
                if index_type == BYTE
                else self._builder.sext(index, ir.IntType(64), name="junction_index")
            )
        result = self._emit_junction_single(source, index, "junction_index_view")
        self._release_expression_temporary(source, source_type)  # type: ignore[attr-defined]
        return result

    def _emit_junction_single(self: Any, source: ir.Value, index: ir.Value, name: str) -> ir.Value:
        """Call the runtime for the junction with one member, which stops the program at the current position."""
        pointer, integer = ir.IntType(8).as_pointer(), ir.IntType(64)
        runtime = self.module.globals.get("sigil_junction_single") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer, integer, pointer, integer)),
            name="sigil_junction_single",
        )
        return self._builder.call(runtime, (source, index, *self._source_place_arguments()), name=name)

    def _emit_junction_part(self: Any, node: ASTNode) -> ir.Value:
        """Emit what the lowering of effects reads of a local junction: its size, or the members that a mask selects."""
        source, *masks = (self._emit_expression(child) for child in node.children)
        if masks:
            return self._emit_junction_view(source, masks[0], keep_true=node.metadata["junction_part"] == "passed")
        runtime = self.module.globals.get("sigil_junction_length") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(64), (source.type,)), name="sigil_junction_length"
        )
        return self._builder.call(runtime, (source,), name="junction_size")

    def _emit_junction_literal(self, node: ASTNode) -> ir.Value:
        junction_type = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
        if not isinstance(junction_type, JunctionType):
            raise self._error("Junction literal has no junction semantic type")

        members: list[tuple[ir.Value, SemanticType, bool]] = []
        resolved_types = node.metadata.get("junction_resolved_member_types", ())
        for index, child in enumerate(node.children):
            actual_type = self._substitute_type(self._node_semantic_type(child), self._type_substitutions)
            member_type = self._substitute_type(
                resolved_types[index] if index < len(resolved_types) else actual_type, self._type_substitutions
            )
            if member_type is None:
                raise self._error("Junction member is missing semantic type")
            protocol_retype = isinstance(actual_type, (OptionType, ResultType)) and self._junction_protocol_conversion(
                actual_type, member_type
            )
            value = (
                ir.Constant(ir.IntType(8), 0)
                if member_type == NONE and child.type == ASTType.NONE_LITERAL
                else self._emit_expression(child, None if protocol_retype else member_type)
            )
            retyped = False
            if protocol_retype:
                source_slot = self._entry_alloca(self._llvm_type(actual_type), "junction_protocol_source")
                result_slot = self._entry_alloca(self._llvm_type(member_type), "junction_protocol_result")
                self._builder.store(value, source_slot)
                callback = self._emit_junction_member_retype_callback(actual_type, member_type)
                self._builder.call(callback, (self._void_pointer(source_slot), self._void_pointer(result_slot)))
                if not self._junction_expression_is_borrowed(child):
                    self._release_expression_temporary(value, actual_type)
                value = self._builder.load(result_slot)
                retyped = True
            elif actual_type != member_type:
                if isinstance(actual_type, JunctionType) and isinstance(member_type, JunctionType):
                    converted = self._emit_junction_retype(value, actual_type, member_type)
                    if converted is not None:
                        if not self._junction_expression_is_borrowed(child):
                            self._release_expression_temporary(value, actual_type)
                        value = converted
                        retyped = True
                if not retyped:
                    value = self._coerce_junction_argument(self._builder, value, actual_type, member_type)
            if self._junction_expression_is_borrowed(child) and not retyped:
                self._retain_managed(value, member_type)
            if (
                not self._type_ops_contains_complex(member_type)  # type: ignore[attr-defined]
                and (
                    self._managed_runtime(member_type, "release") is not None
                    or self._managed_value_needs_traversal(member_type)
                )
                and not any(tracked is value for tracked, _ in getattr(self, "_expression_temporaries", ()))
            ):
                # A later member may leave the expression, as `try` can.
                self._track_expression_temporary(value, member_type)
            members.append((value, member_type, True))
        return self._emit_junction_values(junction_type.mode, members)

    def _emit_builtin_print(self, node: ASTNode) -> ir.Value:
        spread_arguments = node.metadata.get("builtin_spread_arguments")
        if spread_arguments is not None:
            argument_type = self._substitute_type(  # type: ignore[attr-defined]
                self._node_semantic_type(spread_arguments[0]),  # type: ignore[attr-defined]
                self._type_substitutions,  # type: ignore[attr-defined]
            )
            temporaries = []
            values = []
            position = 0
            for source in node.children:
                length = len(source.metadata["spread_items"]) if source.type == ASTType.SPREAD_EXPRESSION else 1
                group = spread_arguments[position : position + length]
                emitted, owned = self._emit_call_arguments(  # type: ignore[attr-defined]
                    [source],
                    group,
                    argument_types=tuple(self._node_semantic_type(item) for item in group),  # type: ignore[attr-defined]
                    source_indices=list(range(length)),
                )
                temporaries.extend(owned)
                for value in emitted:
                    if not any(tracked is value for tracked, _ in owned):
                        value = self._acquire_value(value, argument_type)  # type: ignore[attr-defined]
                        temporary = (value, argument_type)
                        temporaries.append(temporary)
                        self._track_expression_temporary(*temporary)  # type: ignore[attr-defined]
                    values.append(value)
                position += length
            argument = ASTNode(type=ASTType.IDENTIFIER, value="$spread_print_value", token=node.token)
            self._analysis["node_types"][self._keep_synthetic_node(argument)] = argument_type  # type: ignore[attr-defined]
            previous_defaults = self._default_values  # type: ignore[has-type]
            self._default_values = {**previous_defaults, str(argument.value): values[0]}
            try:
                result = self._emit_builtin_print(ASTNode(type=node.type, value=node.value, children=[argument]))
            finally:
                self._default_values = previous_defaults
                self._analysis["node_types"].pop(id(argument), None)  # type: ignore[attr-defined]
            self._release_call_temporaries(temporaries)  # type: ignore[attr-defined]
            return result
        if len(node.children) != 1:
            raise self._error("print requires exactly one argument")
        semantic_type = self._substitute_type(self._node_semantic_type(node.children[0]), self._type_substitutions)  # type: ignore[attr-defined]
        if not isinstance(semantic_type, JunctionType):
            return super()._emit_builtin_print(node)
        if not self._junction_print_supported(semantic_type):
            raise self._error(f"print does not support junction member types in '{semantic_type}'")
        value = self._emit_expression(node.children[0], semantic_type)
        runtime = self.module.globals.get("sigil_junction_print_value") or ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(), ir.IntType(8))),
            name="sigil_junction_print_value",
        )
        result = self._builder.call(runtime, (value, ir.Constant(ir.IntType(8), 1)), name="print_junction")
        if (
            not self._operand_is_borrowed(node.children[0])
            or self._junction_member_expression_owned(node.children[0])
            or node.children[0].metadata.get("junction_member_write_result_owned")
        ):
            if node.children[0].metadata.get("owned_typeops_result") or any(
                tracked is value for tracked, _ in getattr(self, "_expression_temporaries", ())
            ):
                self._release_expression_temporary(value, semantic_type)  # type: ignore[attr-defined]
            else:
                self._release_managed(value, semantic_type)
        return result


JunctionExpressionsCodegenMixin = JunctionCodegenMixin

__all__ = ["JunctionCodegenMixin", "JunctionExpressionsCodegenMixin"]
