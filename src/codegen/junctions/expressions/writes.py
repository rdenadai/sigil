"""Lower junction member assignments and their write callbacks."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.symbols import ProtocolSymbol
from src.analyzer.types import BYTE, ClassType, GenericType, NONE, OptionType, JunctionType, SemanticType
from src.codegen.expressions.lifetimes import REPLACED_READ, keep_value
from src.codegen.junctions.expressions.storage import JunctionStorageCodegenMixin
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode


class JunctionMemberWriteCodegenMixin(JunctionStorageCodegenMixin):
    def _emit_assignment(self, node: ASTNode, *, discard: bool = False) -> ir.Value:
        if node.metadata.get("junction_member_write_plan"):
            target = node.children[0]
            source_node = target.metadata.get("junction_receiver_expression")
            if source_node is not None:
                source_type = self._node_semantic_type(source_node)
                source = self._emit_expression(source_node, source_type)
                if self._junction_expression_is_borrowed(source_node):
                    self._retain_managed(source, source_type)
                name = str(target.value)
                old_slot = self._locals.get(name)
                old_type = self._local_semantic_types.get(name)
                slot = self._entry_alloca(self._llvm_type(source_type), "junction_write_temporary_receiver")
                self._builder.store(source, slot)
                self._locals[name] = slot
                self._local_semantic_types[name] = source_type
                try:
                    return self._emit_junction_member_write(node)
                finally:
                    if old_slot is None:
                        self._locals.pop(name, None)
                        self._local_semantic_types.pop(name, None)
                    else:
                        self._locals[name] = old_slot
                        self._local_semantic_types[name] = old_type
                    self._release_managed(source, source_type)
            return self._emit_junction_member_write(node)
        with self._field_receiver_slot(node.children[0]):
            value = super()._emit_assignment(node, discard=discard)
            if discard or REPLACED_READ not in node.metadata:
                return value
            return keep_value(self, value, self._node_semantic_type(node))  # type: ignore[attr-defined]

    def _emit_unary_expression(self: Any, node: ASTNode, semantic_type: object) -> ir.Value:
        if node.value not in {TokenOperator.INCREMENT, TokenOperator.DECREMENT}:
            return super()._emit_unary_expression(node, semantic_type)  # type: ignore[misc]
        with self._field_receiver_slot(node.children[0]):
            return super()._emit_unary_expression(node, semantic_type)  # type: ignore[misc]

    @contextmanager
    def _field_receiver_slot(self: Any, target: ASTNode) -> Iterator[None]:
        """Evaluate the expression that holds an assigned field once, and keep its value alive for the assignment."""
        source_node = target.metadata.get("junction_receiver_expression")
        if source_node is None:
            yield
            return
        name = str(target.value)
        source_type = self._substitute_type(self._node_semantic_type(source_node), self._type_substitutions)  # type: ignore[attr-defined]
        source = self._own_expression_result(source_node, self._emit_expression(source_node, source_type), source_type)
        # Tracked, so that a `try` in the assigned value releases it when it leaves the function.
        self._track_expression_temporary(source, source_type)
        slot = self._entry_alloca(self._llvm_type(source_type), "field_receiver")
        self._builder.store(source, slot)
        self._locals[name] = slot
        self._local_semantic_types[name] = source_type
        try:
            yield
        finally:
            del self._locals[name], self._local_semantic_types[name]
        self._release_expression_temporary(source, source_type)

    def _emit_junction_member_write(self, node: ASTNode) -> ir.Value:
        target, value_node = node.children
        receiver_name = str(target.value)
        receiver_type = self._local_semantic_types.get(receiver_name)
        if receiver_type is None:
            capture = getattr(self, "_active_captures", {}).get(receiver_name)
            receiver_type = (
                capture[1]
                if capture is not None
                else getattr(self._analysis["symbols"].get(receiver_name), "type", None)
            )
        if not isinstance(receiver_type, JunctionType):
            raise self._error("Junction field write has no junction receiver")
        receiver_slot = self._junction_receiver_slot(receiver_name)
        if receiver_slot is None:
            raise self._error(f"Cannot lower unresolved class receiver '{receiver_name}'")
        receiver = self._builder.load(receiver_slot, name="junction_write_receiver")
        self._retain_managed(receiver, receiver_type)
        pointer = ir.IntType(8).as_pointer()
        operator = node.metadata["junction_member_write_operator"]
        if operator == ":=":
            previous = ir.Constant(pointer, None)
        elif (operand := node.metadata.get("compound_operand")) is not None:
            operand_type = self._node_semantic_type(operand)  # type: ignore[attr-defined]
            previous = self._emit_expression(operand, operand_type)
            self._retain_managed(previous, operand_type)  # type: ignore[attr-defined]
        else:
            previous = self._emit_junction_member_call(target)
        value_type = self._node_semantic_type(value_node)
        value = self._emit_expression(value_node, value_type)
        if self._type_ops_contains_complex(value_type):
            source_value = value
            value = self._acquire_value(value, value_type, track=True)  # type: ignore[attr-defined]
            node.metadata["owned_typeops_result"] = True
            if value_node.metadata.get("owned_typeops_result"):
                self._release_expression_temporary(source_value, value_type)
            elif self._is_raw_typeops_literal(value_node):  # type: ignore[attr-defined]
                self._release_raw_typeops_argument(value_node, source_value, value_type)  # type: ignore[attr-defined]
                getattr(self, "_pending_tuple_owners", {}).pop(id(value_node), None)
        source_slot = self._entry_alloca(
            ir.IntType(8) if value_type == NONE else self._llvm_type(value_type), "junction_write_value"
        )
        self._builder.store(value, source_slot)

        case_type = self.module.context.get_identified_type("sigil.junction_write_case")
        if case_type.is_opaque:
            case_type.set_body(pointer, pointer, pointer)
        writes = node.metadata["junction_member_write_plan"]
        cases = self._entry_alloca(ir.ArrayType(case_type, len(writes)), "junction_write_cases")
        field_path = node.metadata["junction_member_write_path"]
        for index, (member_type, field_type, _) in enumerate(writes):
            member_type = self._substitute_type(member_type, self._type_substitutions)  # type: ignore[attr-defined]
            field_type = self._substitute_type(field_type, self._type_substitutions)  # type: ignore[attr-defined]
            if isinstance(member_type, JunctionType):
                callback = self._emit_nested_junction_write_callback(
                    member_type, field_type, field_path, value_type, operator
                )
                prepared = self._void_pointer(source_slot)
            else:
                input_type = field_type.inner if operator != ":=" and isinstance(field_type, OptionType) else field_type
                converted = self._coerce_junction_argument(self._builder, value, value_type, input_type)
                converted_type = ir.IntType(8) if input_type == NONE else self._llvm_type(input_type)
                converted_slot = self._entry_alloca(converted_type, "junction_write_member_value")
                self._builder.store(converted, converted_slot)
                callback = self._emit_junction_field_write_callback(
                    member_type, field_path, input_type, field_type, operator
                )
                prepared = self._void_pointer(converted_slot)
            entry = ir.Constant(case_type, None)
            entry = self._builder.insert_value(entry, self._emit_string(str(member_type)), 0)
            entry = self._builder.insert_value(entry, callback.bitcast(pointer), 1)
            entry = self._builder.insert_value(entry, prepared, 2)
            self._builder.store(
                entry,
                self._builder.gep(
                    cases, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                ),
            )

        runtime = self.module.globals.get("sigil_junction_map_write") or ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, pointer, pointer, pointer, ir.IntType(64))),
            name="sigil_junction_map_write",
        )
        self._builder.call(
            runtime,
            (
                receiver,
                self._void_pointer(source_slot),
                previous,
                self._void_pointer(cases),
                ir.Constant(ir.IntType(64), len(writes)),
            ),
        )
        if operator != ":=":
            self._release_managed(previous, self._node_semantic_type(target))
        if operator != ":=":
            slot = self._entry_alloca(self._llvm_type(receiver_type), "junction_compound_receiver")
            self._builder.store(receiver, slot)
            previous_slot = self._locals.get(receiver_name)
            previous_type = self._local_semantic_types.get(receiver_name)
            self._locals[receiver_name] = slot
            self._local_semantic_types[receiver_name] = receiver_type
            try:
                result = self._emit_junction_member_call(target)
            finally:
                if previous_slot is None:
                    self._locals.pop(receiver_name, None)
                    self._local_semantic_types.pop(receiver_name, None)
                else:
                    self._locals[receiver_name] = previous_slot
                    self._local_semantic_types[receiver_name] = previous_type
            self._release_managed(receiver, receiver_type)
            return result
        self._release_managed(receiver, receiver_type)
        result_type = self._node_semantic_type(node)
        if value_type == NONE and isinstance(result_type, OptionType):
            return ir.Constant(self._llvm_type(result_type), None)
        return value

    def _emit_nested_junction_write_callback(
        self,
        receiver_type: JunctionType,
        result_type: JunctionType,
        field_path: tuple[str, ...],
        value_type: SemanticType,
        operator: str,
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_write_callback_index", 0)
        self._junction_write_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, pointer, pointer)),
            name=self._module_symbol_name(f".sigil.junction.nested.write.{index}"),
        )
        previous_builder = self._builder
        try:
            builder = ir.IRBuilder(callback.append_basic_block("entry"))
            self._builder = builder
            receiver = builder.load(builder.bitcast(callback.args[0], pointer.as_pointer()))
            previous = (
                builder.load(builder.bitcast(callback.args[2], pointer.as_pointer()))
                if operator != ":="
                else ir.Constant(pointer, None)
            )
            case_type = self.module.context.get_identified_type("sigil.junction_write_case")
            if case_type.is_opaque:
                case_type.set_body(pointer, pointer, pointer)
            cases = builder.alloca(ir.ArrayType(case_type, len(receiver_type.members)))
            source = builder.load(
                builder.bitcast(callback.args[1], self._result_payload_llvm_type(value_type).as_pointer())  # type: ignore[attr-defined]
            )
            for member_index, (member_type, field_type) in enumerate(
                zip(receiver_type.members, result_type.members, strict=True)
            ):
                if isinstance(member_type, JunctionType):
                    apply = self._emit_nested_junction_write_callback(
                        member_type, field_type, field_path, value_type, operator
                    )
                    prepared = callback.args[1]
                else:
                    input_type = (
                        field_type.inner if operator != ":=" and isinstance(field_type, OptionType) else field_type
                    )
                    converted = self._coerce_junction_argument(builder, source, value_type, input_type)
                    slot = builder.alloca(self._result_payload_llvm_type(input_type))  # type: ignore[attr-defined]
                    builder.store(converted, slot)
                    prepared = builder.bitcast(slot, pointer)
                    apply = self._emit_junction_field_write_callback(
                        member_type, field_path, input_type, field_type, operator
                    )
                entry = ir.Constant(case_type, None)
                entry = builder.insert_value(entry, self._emit_string(str(member_type)), 0)
                entry = builder.insert_value(entry, apply.bitcast(pointer), 1)
                entry = builder.insert_value(entry, prepared, 2)
                builder.store(
                    entry,
                    builder.gep(cases, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), member_index)]),
                )
            runtime = self.module.globals.get("sigil_junction_map_write") or ir.Function(
                self.module,
                ir.FunctionType(ir.VoidType(), (pointer, pointer, pointer, pointer, ir.IntType(64))),
                name="sigil_junction_map_write",
            )
            builder.call(
                runtime,
                (
                    receiver,
                    callback.args[1],
                    previous,
                    builder.bitcast(cases, pointer),
                    ir.Constant(ir.IntType(64), len(receiver_type.members)),
                ),
            )
            builder.ret_void()
        finally:
            self._builder = previous_builder
        return callback

    def _emit_junction_field_write_callback(
        self,
        receiver_type: SemanticType,
        field_path: tuple[str, ...],
        value_type: SemanticType,
        field_type: SemanticType,
        operator: str = ":=",
    ) -> ir.Function:
        if self._protocol_value_type(receiver_type):
            if len(field_path) > 1:
                return self._emit_junction_protocol_nested_field_write_callback(
                    receiver_type, field_path, value_type, field_type, operator
                )
            return self._emit_junction_protocol_field_write_callback(
                receiver_type, field_path[0], value_type, field_type, operator
            )
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_write_callback_index", 0)
        self._junction_write_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, pointer, pointer)),
            name=self._module_symbol_name(f".sigil.junction.write.{index}"),
        )
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        receiver_address = builder.bitcast(callback.args[0], self._llvm_type(receiver_type).as_pointer())
        receiver = builder.load(receiver_address)
        current_type = receiver_type
        for index, field_name in enumerate(field_path):
            class_type = current_type.base if isinstance(current_type, GenericType) else current_type
            if not isinstance(class_type, ClassType):
                raise self._error(f"Cannot lower junction field write through {current_type}")
            layout_name = (
                self._specialized_class_name(current_type.base.name, current_type.arguments)
                if isinstance(current_type, GenericType)
                else class_type.name
            )
            field_pointer = self._object_field_pointer(receiver, layout_name, field_name, builder)  # type: ignore[attr-defined]
            if index == len(field_path) - 1:
                self._refuse_frozen_object(receiver, builder, adapter=True)  # type: ignore[attr-defined]
            else:
                current_type = self._class_field_types[layout_name][field_name]
                if self._protocol_value_type(current_type):
                    apply = self._emit_junction_field_write_callback(
                        current_type, field_path[index + 1 :], value_type, field_type, operator
                    )
                    builder.call(
                        apply,
                        (builder.bitcast(field_pointer, pointer), callback.args[1], callback.args[2]),
                    )
                    builder.ret_void()
                    return callback
                receiver = builder.load(field_pointer)
        target_llvm_type = self._result_payload_llvm_type(field_type)  # type: ignore[attr-defined]
        if value_type == NONE:
            value = ir.Constant(target_llvm_type, None)
        else:
            source_pointer = builder.bitcast(callback.args[1], self._llvm_type(value_type).as_pointer())
            value = builder.load(source_pointer)
        if isinstance(field_type, OptionType) and value_type != NONE and operator == ":=":
            previous_builder = self._builder
            self._builder = builder
            try:
                value = self._coerce_option_payload(value, field_type, source_type=value_type)
            finally:
                self._builder = previous_builder
        if operator != ":=":
            previous_builder = self._builder
            self._builder = builder
            try:
                old_value = builder.load(builder.bitcast(callback.args[2], target_llvm_type.as_pointer()))
                value = self._emit_compound_value(operator, old_value, value, field_type, value_type)
            finally:
                self._builder = previous_builder
        if self._type_ops_contains_complex(field_type):
            value = self._acquire_value(value, field_type, builder)  # type: ignore[attr-defined]
        if value.type != target_llvm_type:
            if isinstance(value.type, ir.IntType) and isinstance(target_llvm_type, ir.IntType):
                value = (
                    builder.zext(value, target_llvm_type)
                    if value_type == BYTE
                    else builder.sext(value, target_llvm_type)
                )
            elif isinstance(value.type, ir.IntType) and isinstance(target_llvm_type, (ir.FloatType, ir.DoubleType)):
                value = (
                    builder.uitofp(value, target_llvm_type)
                    if value_type == BYTE
                    else builder.sitofp(value, target_llvm_type)
                )
            elif isinstance(value.type, ir.FloatType) and isinstance(target_llvm_type, ir.DoubleType):
                value = builder.fpext(value, target_llvm_type)
            elif isinstance(value.type, ir.PointerType) and isinstance(target_llvm_type, ir.PointerType):
                value = builder.bitcast(value, target_llvm_type)
            else:
                raise self._error(f"Cannot lower junction field assignment from {value_type} to {field_type}")

        new_slot = builder.alloca(target_llvm_type, name="junction_field_new_value")
        builder.store(value, new_slot)
        if self._type_ops_contains_complex(field_type):
            old_value = builder.load(field_pointer, name="junction_field_old_value")
            self._release_typeops_value(old_value, field_type, builder)
        elif self._assignment_target_owned(field_type):
            callbacks = self._emit_type_ops_callbacks(field_type)
            builder.call(callbacks[1], (builder.bitcast(new_slot, pointer),))
            old_value = builder.load(field_pointer, name="junction_field_old_value")
            old_slot = builder.alloca(target_llvm_type, name="junction_field_old_slot")
            builder.store(old_value, old_slot)
            builder.call(callbacks[2], (builder.bitcast(old_slot, pointer),))
        builder.store(value, field_pointer)
        builder.ret_void()
        return callback

    def _emit_junction_protocol_nested_field_write_callback(
        self,
        receiver_type: SemanticType,
        field_path: tuple[str, ...],
        value_type: SemanticType,
        field_type: SemanticType,
        operator: str = ":=",
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_write_callback_index", 0)
        self._junction_write_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, pointer, pointer)),
            name=self._module_symbol_name(f".sigil.junction.protocol.nested.write.{index}"),
        )
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        protocol_value = builder.load(builder.bitcast(callback.args[0], self._llvm_type(receiver_type).as_pointer()))
        data = builder.extract_value(protocol_value, 0)
        witness = builder.extract_value(protocol_value, 1)
        protocol_name = self._protocol_global_name(receiver_type)
        protocol = self._protocols.get(protocol_name)  # type: ignore[attr-defined]
        if not isinstance(protocol, ProtocolSymbol):
            raise self._error(f"Unknown protocol '{protocol_name}' in nested junction write")
        bindings = (
            dict(zip(protocol.type_parameters, receiver_type.arguments, strict=True))
            if isinstance(receiver_type, GenericType)
            else {}
        )
        if isinstance(receiver_type, GenericType):
            bindings.update(dict(receiver_type.associated_bindings))
        nested_type = self._substitute_type(protocol.attributes[field_path[0]].type, bindings)  # type: ignore[attr-defined]
        read_slot = self._protocol_slots[protocol_name][f"{field_path[0]}.read"]
        function_pointer = builder.load(
            builder.gep(witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), read_slot)])
        )
        read = builder.bitcast(function_pointer, ir.FunctionType(self._llvm_type(nested_type), (pointer,)).as_pointer())
        nested_value = builder.call(read, (data,))
        nested_slot = builder.alloca(self._llvm_type(nested_type), name="junction_nested_field_receiver")
        builder.store(nested_value, nested_slot)
        apply = self._emit_junction_field_write_callback(nested_type, field_path[1:], value_type, field_type, operator)
        builder.call(apply, (builder.bitcast(nested_slot, pointer), callback.args[1], callback.args[2]))
        builder.ret_void()
        return callback

    def _emit_junction_protocol_field_write_callback(
        self,
        receiver_type: SemanticType,
        field_name: str,
        value_type: SemanticType,
        field_type: SemanticType,
        operator: str = ":=",
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_write_callback_index", 0)
        self._junction_write_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, pointer, pointer)),
            name=self._module_symbol_name(f".sigil.junction.protocol.write.{index}"),
        )
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        protocol_value = builder.load(builder.bitcast(callback.args[0], self._llvm_type(receiver_type).as_pointer()))
        data = builder.extract_value(protocol_value, 0, name="junction_protocol_data")
        witness = builder.extract_value(protocol_value, 1, name="junction_protocol_witness")
        protocol_name = self._protocol_global_name(receiver_type)
        slot = self._protocol_slots[protocol_name][f"{field_name}.write"]
        function_pointer = builder.load(
            builder.gep(witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), slot)]),
            name="junction_protocol_field_write_pointer",
        )
        function_type = ir.FunctionType(ir.VoidType(), (pointer, self._result_payload_llvm_type(field_type)))  # type: ignore[attr-defined]
        callee = builder.bitcast(function_pointer, function_type.as_pointer())
        value = (
            ir.Constant(ir.IntType(8), 0)
            if field_type == NONE
            else builder.load(builder.bitcast(callback.args[1], self._llvm_type(value_type).as_pointer()))
        )
        if operator != ":=":
            previous_builder = self._builder
            self._builder = builder
            try:
                old_value = builder.load(
                    builder.bitcast(callback.args[2], self._result_payload_llvm_type(field_type).as_pointer())  # type: ignore[attr-defined]
                )
                value = self._emit_compound_value(operator, old_value, value, field_type, value_type)
            finally:
                self._builder = previous_builder
        builder.call(callee, (data, value), name="junction_protocol_field_write")
        builder.ret_void()
        return callback
