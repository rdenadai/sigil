"""Runtime storage, type operations, and printing for junction values."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, ProtocolSymbol
from src.analyzer.types import (
    BOOL,
    BYTE,
    COMPLEX,
    ArrayType,
    ClassType,
    CollectionType,
    FLOAT32,
    FLOAT64,
    FunctionType,
    GenericType,
    INT8,
    INT32,
    INT64,
    IteratorType,
    MapType,
    NONE,
    OptionType,
    ProtocolType,
    RecordType,
    ResultType,
    JunctionType,
    SemanticType,
    STRING,
    TupleType,
    can_assign,
)
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType


class JunctionCodegenMixin:
    _junction_retype_callbacks: dict[tuple[SemanticType, SemanticType, bool], ir.Function]

    @staticmethod
    def _member_access_returns_call(node: ASTNode) -> bool:
        member = node
        while member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
            member = member.children[0]
        return member.type == ASTType.CALL_EXPRESSION

    def _operand_is_borrowed(self, node: ASTNode) -> bool:
        """Report whether an operand names a stored value, which the result must retain."""
        return node.type in {
            ASTType.IDENTIFIER,
            ASTType.CLASS_MEMBER_ACCESS,
            ASTType.ASSIGNMENT_EXPRESSION,
        } and not self._member_access_returns_call(node)

    def _junction_expression_is_borrowed(self, node: ASTNode) -> bool:
        return self._operand_is_borrowed(node) and not (
            node.metadata.get("owned_typeops_result")
            or self._junction_member_expression_owned(node)
            or self._junction_member_write_result_owned(node)
        )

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
        return super()._emit_assignment(node, discard=discard)

    def _llvm_type(self, semantic_type: object, *, length: int | None = None) -> ir.Type:
        if isinstance(semantic_type, JunctionType):
            return ir.IntType(8).as_pointer()
        return super()._llvm_type(semantic_type, length=length)

    def _type_ops_supported(self, semantic_type: SemanticType, seen: set[str] | None = None) -> bool:
        if isinstance(semantic_type, JunctionType):
            seen = set() if seen is None else seen
            if semantic_type.name in seen:
                return False
            seen.add(semantic_type.name)
            try:
                return all(self._junction_member_type_ops_supported(member, seen) for member in semantic_type.members)
            finally:
                seen.remove(semantic_type.name)
        return super()._type_ops_supported(semantic_type, seen)

    def _junction_member_type_ops_supported(self, semantic_type: SemanticType, seen: set[str]) -> bool:
        if (
            isinstance(semantic_type, TupleType)
            and not semantic_type.variadic
            and all(
                self._junction_optional_complex(member) or self._type_ops_supported(member, seen)
                for member in semantic_type.elements
            )
        ):
            return True
        if isinstance(semantic_type, ResultType) and (
            self._junction_optional_complex(semantic_type.success)
            and self._type_ops_supported(semantic_type.error, seen)
            or self._junction_optional_complex(semantic_type.error)
            and self._type_ops_supported(semantic_type.success, seen)
        ):
            return True
        return self._junction_optional_complex(semantic_type) or self._type_ops_supported(semantic_type, seen)

    @staticmethod
    def _junction_optional_complex(semantic_type: SemanticType) -> bool:
        while isinstance(semantic_type, OptionType):
            semantic_type = semantic_type.inner
        return semantic_type == COMPLEX

    def _junction_type_ops_descriptor(self, semantic_type: SemanticType) -> ir.GlobalVariable:
        allow_complex = self._type_ops_contains_complex(semantic_type) and self._junction_member_type_ops_supported(
            semantic_type, set()
        )
        return self._type_ops_descriptor(semantic_type, allow_complex=allow_complex)

    def _type_ops_copy_owns(self, semantic_type: SemanticType) -> bool:
        if isinstance(semantic_type, JunctionType):
            return True
        return super()._type_ops_copy_owns(semantic_type)

    def _type_ops_size(self, semantic_type: SemanticType) -> int:
        if isinstance(semantic_type, JunctionType):
            return 8
        return super()._type_ops_size(semantic_type)

    def _type_ops_alignment(self, semantic_type: SemanticType) -> int:
        if isinstance(semantic_type, JunctionType):
            return 8
        return super()._type_ops_alignment(semantic_type)

    def _type_ops_llvm_type(self, semantic_type: SemanticType) -> ir.Type:
        if isinstance(semantic_type, JunctionType):
            return ir.IntType(8).as_pointer()
        return super()._type_ops_llvm_type(semantic_type)

    def _emit_type_ops_callbacks(self, semantic_type: SemanticType) -> tuple[ir.Function, ...]:
        if not isinstance(semantic_type, JunctionType):
            return super()._emit_type_ops_callbacks(semantic_type)
        callbacks = self._type_ops_callbacks_cache.get(semantic_type)
        if callbacks is not None:
            return callbacks

        pointer = ir.IntType(8).as_pointer()
        slot_type = pointer.as_pointer()
        suffix = str(semantic_type)
        copy = self._new_type_ops_function(f".sigil.typeops.{suffix}.copy", ir.VoidType(), (pointer, pointer))
        copy_builder = ir.IRBuilder(copy.append_basic_block("entry"))
        value = copy_builder.load(copy_builder.bitcast(copy.args[1], slot_type), name="junction_copy_source")
        copy_builder.store(value, copy_builder.bitcast(copy.args[0], slot_type))
        retain_runtime = self.module.globals.get("sigil_junction_retain") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_junction_retain"
        )
        copy_builder.call(retain_runtime, (value,))
        copy_builder.ret_void()

        retain = self._new_type_ops_function(f".sigil.typeops.{suffix}.retain", ir.VoidType(), (pointer,))
        retain_builder = ir.IRBuilder(retain.append_basic_block("entry"))
        value = retain_builder.load(retain_builder.bitcast(retain.args[0], slot_type))
        retain_builder.call(retain_runtime, (value,))
        retain_builder.ret_void()

        release = self._new_type_ops_function(f".sigil.typeops.{suffix}.release", ir.VoidType(), (pointer,))
        release_builder = ir.IRBuilder(release.append_basic_block("entry"))
        value = release_builder.load(release_builder.bitcast(release.args[0], slot_type))
        release_runtime = self.module.globals.get("sigil_junction_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_junction_release"
        )
        release_builder.call(release_runtime, (value,))
        release_builder.ret_void()

        freeze = self._new_type_ops_function(f".sigil.typeops.{suffix}.freeze", ir.IntType(1), (pointer,))
        freeze_builder = ir.IRBuilder(freeze.append_basic_block("entry"))
        freeze_runtime = self.module.globals.get("sigil_junction_freeze") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(8), (pointer,)), name="sigil_junction_freeze"
        )
        value = freeze_builder.load(freeze_builder.bitcast(freeze.args[0], slot_type))
        frozen = freeze_builder.call(freeze_runtime, (value,))
        freeze_builder.ret(freeze_builder.icmp_unsigned("!=", frozen, ir.Constant(ir.IntType(8), 0)))

        equal = self._new_type_ops_function(f".sigil.typeops.{suffix}.equal", ir.IntType(1), (pointer, pointer))
        equal_builder = ir.IRBuilder(equal.append_basic_block("entry"))
        left = equal_builder.load(equal_builder.bitcast(equal.args[0], slot_type))
        right = equal_builder.load(equal_builder.bitcast(equal.args[1], slot_type))
        equals_runtime = self.module.globals.get("sigil_junction_equals") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(8), (pointer, pointer)), name="sigil_junction_equals"
        )
        equal_builder.ret(
            equal_builder.icmp_unsigned(
                "!=", equal_builder.call(equals_runtime, (left, right)), ir.Constant(ir.IntType(8), 0)
            )
        )

        hash_function = self._new_type_ops_function(f".sigil.typeops.{suffix}.hash", ir.IntType(64), (pointer,))
        hash_builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
        value = hash_builder.load(hash_builder.bitcast(hash_function.args[0], slot_type))
        hash_runtime = self.module.globals.get("sigil_junction_hash") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(64), (pointer,)), name="sigil_junction_hash"
        )
        hash_builder.ret(hash_builder.call(hash_runtime, (value,)))

        base_callbacks = (copy, retain, release, freeze, equal, hash_function)
        callbacks = (*base_callbacks, self._emit_content_equal(semantic_type, base_callbacks))
        self._type_ops_callbacks_cache[semantic_type] = callbacks
        return callbacks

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
                self._junction_member_expression_owned(node)
            ):
                if node.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, semantic_type)  # type: ignore[attr-defined]
                    node.metadata.pop("owned_typeops_result", None)
                else:
                    self._release_managed(value, semantic_type)
            return self._builder.trunc(result, ir.IntType(1), name="junction_condition")
        if node.type == ASTType.JUNCTION_LITERAL:
            if isinstance(expected_type, OptionType):
                return super()._emit_expression(node, expected_type)
            return self._emit_junction_literal(node)
        if node.type == ASTType.INDEX_EXPRESSION:
            return self._widen_scalar(node, self._emit_junction_index(node), expected_type)
        if node.type == ASTType.CLASS_MEMBER_ACCESS and node.metadata.get("scalar_temporary_receiver"):
            return self._widen_scalar(
                node, self._emit_scalar_temporary_member_access(node, expected_type), expected_type
            )
        if node.type == ASTType.CLASS_MEMBER_ACCESS and node.metadata.get("junction_scalar_receiver_distributed"):
            return self._emit_scalar_receiver_distributed_method(node)
        if node.type == ASTType.CLASS_MEMBER_ACCESS and node.metadata.get("junction_member_plan"):
            if node.metadata.get("junction_receiver_expression") is not None:
                return self._emit_temporary_junction_member_access(node)
            return self._emit_junction_member_call(node)
        if node.type == ASTType.ASSIGNMENT_EXPRESSION and node.metadata.get("junction_member_write_plan"):
            return self._emit_assignment(node)
        if (
            node.type == ASTType.CALL_EXPRESSION
            and node.metadata.get("junction_callable_receiver_expression") is not None
        ):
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
        return self._widen_scalar(node, value, expected_type)

    def _emit_indexed_junction_callable_call(self, node: ASTNode) -> ir.Value:
        source_node = node.metadata["junction_callable_receiver_expression"]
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
        if not self._junction_expression_is_borrowed(source_node):
            self._release_managed(source, source_type)
        return result

    def _emit_scalar_temporary_member_access(self, node: ASTNode, expected_type: object) -> ir.Value:
        source_node = node.metadata["junction_receiver_expression"]
        source_type = self._node_semantic_type(source_node)
        temporary_start = len(getattr(self, "_expression_temporaries", ()))
        source = self._emit_expression(source_node, source_type)
        name = str(node.value)
        previous_slot = self._locals.get(name)
        previous_type = self._local_semantic_types.get(name)
        slot = self._entry_alloca(self._llvm_type(source_type), "scalar_temporary_receiver")
        self._builder.store(source, slot)
        self._locals[name] = slot
        self._local_semantic_types[name] = source_type
        if node.metadata.get("junction_scalar_receiver_distributed") and not self._junction_expression_is_borrowed(
            source_node
        ):
            if not any(value is source for value, _ in getattr(self, "_expression_temporaries", ())):
                self._track_expression_temporary(source, source_type)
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
        leaf = source_node
        while leaf.type == ASTType.CLASS_MEMBER_ACCESS and leaf.children:
            leaf = leaf.children[0]
        if leaf.type == ASTType.CALL_EXPRESSION or self._junction_member_expression_owned(source_node):
            if not any(value is source for value, _ in getattr(self, "_expression_temporaries", ())):
                self._track_expression_temporary(source, source_type)
        if self._member_access_returns_call(node):
            # The result has its own reference, so the receiver does not have to live until the statement ends.
            for value, kind in reversed(getattr(self, "_expression_temporaries", [])[temporary_start:]):
                if value is not result:
                    self._release_expression_temporary(value, kind)
        return result

    def _emit_temporary_junction_member_access(self, node: ASTNode) -> ir.Value:
        source_node = node.metadata["junction_receiver_expression"]
        source_type = self._node_semantic_type(source_node)
        if not isinstance(source_type, JunctionType):
            raise self._error("Temporary member receiver has no junction type")
        source = self._emit_expression(source_node, source_type)
        receiver_name = str(node.value)
        old_slot = self._locals.get(receiver_name)
        old_type = self._local_semantic_types.get(receiver_name)
        slot = self._entry_alloca(self._llvm_type(source_type), "junction_temporary_receiver")
        self._builder.store(source, slot)
        self._locals[receiver_name] = slot
        self._local_semantic_types[receiver_name] = source_type
        try:
            result = self._emit_junction_member_call(node)
        finally:
            if old_slot is None:
                self._locals.pop(receiver_name, None)
                self._local_semantic_types.pop(receiver_name, None)
            else:
                self._locals[receiver_name] = old_slot
                self._local_semantic_types[receiver_name] = old_type
        if not self._junction_expression_is_borrowed(source_node):
            self._release_managed(source, source_type)
        return result

    def _emit_junction_index(self, node: ASTNode) -> ir.Value:
        source_node, index_node = node.children
        source_type = self._node_semantic_type(source_node)
        if not isinstance(source_type, JunctionType):
            raise self._error("Junction index source has no junction type")
        source = self._emit_expression(source_node, source_type)
        if self._junction_expression_is_borrowed(source_node):
            self._retain_managed(source, source_type)
        index_type = self._node_semantic_type(index_node)
        index = self._emit_expression(index_node, index_type)
        if index.type != ir.IntType(64):
            index = (
                self._builder.zext(index, ir.IntType(64), name="junction_index")
                if index_type == BYTE
                else self._builder.sext(index, ir.IntType(64), name="junction_index")
            )
        pointer = ir.IntType(8).as_pointer()
        runtime = self.module.globals.get("sigil_junction_single") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer, ir.IntType(64))), name="sigil_junction_single"
        )
        result = self._builder.call(runtime, (source, index), name="junction_index_view")
        self._release_managed(source, source_type)
        return result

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
        previous = self._emit_junction_member_call(target) if operator != ":=" else ir.Constant(pointer, None)
        value_type = self._node_semantic_type(value_node)
        value = ir.Constant(ir.IntType(8), 0) if value_type == NONE else self._emit_expression(value_node, value_type)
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
            name=f".sigil.junction.nested.write.{index}",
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
            source = builder.load(builder.bitcast(callback.args[1], self._llvm_type(value_type).as_pointer()))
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
                    slot = builder.alloca(self._llvm_type(input_type))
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
            name=f".sigil.junction.write.{index}",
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
            field_index = self._class_fields[layout_name][field_name]
            field_pointer = builder.gep(
                receiver,
                [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index + 3)],
                inbounds=True,
            )
            if index != len(field_path) - 1:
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
        target_llvm_type = self._llvm_type(field_type)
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
                value = self._emit_compound_value(operator, old_value, value, field_type)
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
            name=f".sigil.junction.protocol.nested.write.{index}",
        )
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        protocol_value = builder.load(builder.bitcast(callback.args[0], self._llvm_type(receiver_type).as_pointer()))
        data = builder.extract_value(protocol_value, 0)
        witness = builder.extract_value(protocol_value, 1)
        protocol_name = self._protocol_global_name(receiver_type)
        protocol = self._analysis["symbols"].get(protocol_name) or self._symbol_by_codegen_name(protocol_name)
        if not isinstance(protocol, ProtocolSymbol):
            raise self._error(f"Unknown protocol '{protocol_name}' in nested junction write")
        bindings = (
            dict(zip(protocol.type_parameters, receiver_type.arguments, strict=True))
            if isinstance(receiver_type, GenericType)
            else {}
        )
        if isinstance(receiver_type, GenericType):
            bindings.update(dict(receiver_type.associated_bindings))
        nested_type = self._substitute_type(protocol.attributes[field_path[0]].type, bindings)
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
            name=f".sigil.junction.protocol.write.{index}",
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
        function_type = ir.FunctionType(ir.VoidType(), (pointer, self._llvm_type(field_type)))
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
                old_value = builder.load(builder.bitcast(callback.args[2], self._llvm_type(field_type).as_pointer()))
                value = self._emit_compound_value(operator, old_value, value, field_type)
            finally:
                self._builder = previous_builder
        builder.call(callee, (data, value), name="junction_protocol_field_write")
        builder.ret_void()
        return callback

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
            self.module, ir.FunctionType(ir.VoidType(), (pointer, pointer)), name=f".sigil.junction.unary.{index}"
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
                id(operand_node): operand_type,
                id(operation): result_type,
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

        branch_type = semantic_type if isinstance(semantic_type, OptionType) else None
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
            left_value = self._emit_junction_values(mode, [(left_value, left_type, left_owned)])
            left_owned = True
        if not right_is_junction:
            right_value = self._emit_junction_values(mode, [(right_value, right_type, right_owned)])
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
        for index, ((left_member, right_member), output_type) in enumerate(
            zip(combinations, result_type.members, strict=True)
        ):
            callback = self._emit_junction_binary_callback(node, left_member, right_member, output_type)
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
        self, expression: ASTNode, left_type: SemanticType, right_type: SemanticType, result_type: SemanticType
    ) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_binary_callback_index", 0)
        self._junction_binary_callback_index = index + 1
        function = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, pointer, pointer)),
            name=f".sigil.junction.binary.{index}",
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
        previous_analysis_types = {
            id(item): analysis_types.get(id(item)) for item in (left_node, right_node, operation)
        }
        try:
            self._builder = ir.IRBuilder(function.append_basic_block("entry"))
            self._locals = {
                "__junction_left": self._builder.bitcast(function.args[0], self._llvm_type(left_type).as_pointer()),
                "__junction_right": self._builder.bitcast(function.args[1], self._llvm_type(right_type).as_pointer()),
            }
            self._local_semantic_types = {"__junction_left": left_type, "__junction_right": right_type}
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
                id(left_node): left_type,
                id(right_node): right_type,
                id(operation): result_type,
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
            members.append((value, member_type, True))
        return self._emit_junction_values(junction_type.mode, members)

    def _junction_protocol_conversion(self, source: SemanticType, target: SemanticType) -> bool:
        if isinstance(source, OptionType) and isinstance(target, OptionType):
            return self._junction_protocol_conversion(source.inner, target.inner)
        if isinstance(source, ResultType) and isinstance(target, ResultType):
            return self._junction_protocol_conversion(source.success, target.success)
        return (
            isinstance(source, ClassType) or isinstance(source, GenericType) and isinstance(source.base, ClassType)
        ) and self._protocol_value_type(target)

    def _emit_junction_retype(self, value: ir.Value, source_type: JunctionType, target_type: JunctionType) -> ir.Value:
        cases = self._junction_retype_cases(source_type, target_type)
        if cases is None:
            raise self._error(f"Cannot retype junction {source_type} as {target_type}")
        pointer = ir.IntType(8).as_pointer()
        runtime = self.module.globals.get("sigil_junction_retype") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer, pointer, ir.IntType(64))),
            name="sigil_junction_retype",
        )
        return self._builder.call(runtime, (value, cases, ir.Constant(ir.IntType(64), len(source_type.members))))

    def _junction_retype_cases(self, source_type: JunctionType, target_type: JunctionType) -> ir.Value | None:
        if source_type.mode != target_type.mode:
            return None
        members = []
        for source_member in source_type.members:
            target_member = next(
                (allowed for allowed in target_type.members if self._junction_retype_supported(source_member, allowed)),
                None,
            )
            if target_member is None:
                return None
            members.append((source_member, target_member))

        pointer = ir.IntType(8).as_pointer()
        case_type = self.module.context.get_identified_type("sigil.junction_retype_case")
        if case_type.is_opaque:
            case_type.set_body(pointer, pointer, pointer, pointer, pointer, ir.IntType(64), pointer)
        cases = self._entry_alloca(ir.ArrayType(case_type, len(members)), "junction_retype_cases")
        for index, (source_member, target_member) in enumerate(members):
            nested = ir.Constant(pointer, None)
            nested_count = 0
            convert = ir.Constant(pointer, None)
            if (
                isinstance(source_member, JunctionType)
                and isinstance(target_member, JunctionType)
                and source_member != target_member
            ):
                nested_cases = self._junction_retype_cases(source_member, target_member)
                if nested_cases is None:
                    return None
                nested = nested_cases
                nested_count = len(source_member.members)
            elif source_member != target_member:
                convert = self._emit_junction_member_retype_callback(source_member, target_member).bitcast(pointer)
            printer = self._junction_print_callback(target_member)
            fields = (
                self._emit_string(str(source_member)),
                self._junction_type_ops_descriptor(target_member).bitcast(pointer),
                self._emit_string(str(target_member)),
                printer.bitcast(pointer) if printer is not None else ir.Constant(pointer, None),
                nested,
                ir.Constant(ir.IntType(64), nested_count),
                convert,
            )
            entry = ir.Constant(case_type, None)
            for field_index, field_value in enumerate(fields):
                entry = self._builder.insert_value(entry, field_value, field_index)
            self._builder.store(
                entry,
                self._builder.gep(
                    cases, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                ),
            )
        return self._void_pointer(cases)

    def _junction_retype_supported(self, source_type: SemanticType, target_type: SemanticType) -> bool:
        if source_type == target_type:
            return True
        if isinstance(source_type, JunctionType) and isinstance(target_type, JunctionType):
            return source_type.mode == target_type.mode and all(
                any(self._junction_retype_supported(member, allowed) for allowed in target_type.members)
                for member in source_type.members
            )
        numeric = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}
        if source_type in numeric and target_type in numeric:
            return can_assign(target_type, source_type)
        if isinstance(source_type, IteratorType) and isinstance(target_type, IteratorType):
            return (
                not isinstance(source_type.element, JunctionType)
                and not isinstance(target_type.element, JunctionType)
                and self._type_ops_supported(target_type.element)
                and self._junction_retype_supported(source_type.element, target_type.element)
            )
        if isinstance(source_type, MapType) and isinstance(target_type, MapType):
            return (
                not isinstance(source_type.key, JunctionType)
                and not isinstance(source_type.value, JunctionType)
                and not isinstance(target_type.key, JunctionType)
                and not isinstance(target_type.value, JunctionType)
                and self._type_ops_supported(target_type.key)
                and self._type_ops_supported(target_type.value)
                and self._junction_retype_supported(source_type.key, target_type.key)
                and self._junction_retype_supported(source_type.value, target_type.value)
            )
        if isinstance(source_type, ArrayType) and isinstance(target_type, ArrayType):
            return (
                source_type.length == target_type.length
                and not isinstance(source_type.element, JunctionType)
                and not isinstance(target_type.element, JunctionType)
                and self._type_ops_supported(target_type.element)
                and self._junction_retype_supported(source_type.element, target_type.element)
            )
        if isinstance(source_type, CollectionType) and isinstance(target_type, CollectionType):
            if source_type.name.startswith("set[") and target_type.name.startswith("set["):
                return (
                    not isinstance(source_type.element, JunctionType)
                    and not isinstance(target_type.element, JunctionType)
                    and self._type_ops_supported(target_type.element)
                    and self._junction_retype_supported(source_type.element, target_type.element)
                )
            return (
                source_type.name.startswith("list[")
                and target_type.name.startswith("list[")
                and not isinstance(source_type.element, JunctionType)
                and not isinstance(target_type.element, JunctionType)
                and self._type_ops_supported(target_type.element)
                and self._junction_retype_supported(source_type.element, target_type.element)
            )
        if isinstance(source_type, TupleType) and isinstance(target_type, TupleType):
            return (
                not source_type.variadic
                and not target_type.variadic
                and len(source_type.elements) == len(target_type.elements)
                and self._junction_member_type_ops_supported(target_type, set())
                and all(
                    source == target
                    or source in numeric
                    and target in numeric
                    and can_assign(target, source)
                    or isinstance(source, ClassType)
                    and isinstance(target, ClassType)
                    and self._junction_retype_supported(source, target)
                    or isinstance(source, ClassType)
                    and isinstance(target, GenericType)
                    and isinstance(target.base, ClassType)
                    and self._junction_retype_supported(source, target)
                    or isinstance(source, GenericType)
                    and isinstance(source.base, ClassType)
                    and isinstance(target, GenericType)
                    and isinstance(target.base, ClassType)
                    and self._junction_retype_supported(source, target)
                    or isinstance(source, OptionType)
                    and isinstance(target, OptionType)
                    and source.inner in numeric
                    and target.inner in numeric
                    and self._junction_retype_supported(source, target)
                    for source, target in zip(source_type.elements, target_type.elements, strict=True)
                )
            )
        if isinstance(source_type, ResultType) and isinstance(target_type, ResultType):
            return self._junction_member_type_ops_supported(target_type, set()) and all(
                source == target
                or source in numeric
                and target in numeric
                and can_assign(target, source)
                or isinstance(source, ClassType)
                and isinstance(target, ClassType)
                and self._junction_retype_supported(source, target)
                or isinstance(source, ClassType)
                and isinstance(target, GenericType)
                and isinstance(target.base, ClassType)
                and self._junction_retype_supported(source, target)
                or isinstance(source, GenericType)
                and isinstance(source.base, ClassType)
                and isinstance(target, GenericType)
                and isinstance(target.base, ClassType)
                and self._junction_retype_supported(source, target)
                or (
                    isinstance(source, ClassType)
                    or isinstance(source, GenericType)
                    and isinstance(source.base, ClassType)
                )
                and self._protocol_value_type(target)
                and self._junction_retype_supported(source, target)
                or isinstance(source, OptionType)
                and isinstance(target, OptionType)
                and (
                    not self._type_ops_copy_owns(target)
                    or self._junction_optional_complex(target)
                    or isinstance(source.inner, ClassType)
                    and isinstance(target.inner, ClassType)
                    or self._protocol_value_type(target.inner)
                    or isinstance(source.inner, OptionType)
                    and isinstance(target.inner, OptionType)
                    and self._type_ops_supported(target)
                )
                and self._junction_retype_supported(source, target)
                for source, target in (
                    (source_type.success, target_type.success),
                    (source_type.error, target_type.error),
                )
            )
        if isinstance(source_type, OptionType) and isinstance(target_type, OptionType):
            if source_type.inner in numeric and target_type.inner in numeric:
                return can_assign(target_type.inner, source_type.inner)
            if isinstance(source_type.inner, OptionType) and isinstance(target_type.inner, OptionType):
                return (
                    self._junction_optional_complex(target_type) or self._type_ops_supported(target_type)
                ) and self._junction_retype_supported(source_type.inner, target_type.inner)
            if self._protocol_value_type(target_type.inner):
                return self._junction_retype_supported(source_type.inner, target_type.inner)
            if (
                isinstance(source_type.inner, GenericType)
                and isinstance(source_type.inner.base, ClassType)
                and isinstance(target_type.inner, GenericType)
                and isinstance(target_type.inner.base, ClassType)
            ):
                return self._junction_retype_supported(source_type.inner, target_type.inner)
            if (
                isinstance(source_type.inner, ClassType)
                and isinstance(target_type.inner, GenericType)
                and isinstance(target_type.inner.base, ClassType)
            ):
                return self._junction_retype_supported(source_type.inner, target_type.inner)
            return (
                isinstance(source_type.inner, ClassType)
                and isinstance(target_type.inner, ClassType)
                and self._junction_retype_supported(source_type.inner, target_type.inner)
            )
        if (
            isinstance(target_type, GenericType)
            and isinstance(target_type.base, ClassType)
            and (
                isinstance(source_type, ClassType)
                or isinstance(source_type, GenericType)
                and isinstance(source_type.base, ClassType)
            )
        ):
            source_name = source_type.name if isinstance(source_type, ClassType) else source_type.base.name
            source_symbol = self._class_symbol_by_name(source_name)
            target_symbol = self._class_symbol_by_name(target_type.base.name)
            if not isinstance(source_symbol, ClassSymbol) or not isinstance(target_symbol, ClassSymbol):
                return False
            if target_symbol.name not in source_symbol.mro:
                return False
            substitutions = (
                dict(zip(source_symbol.type_parameters, source_type.arguments, strict=True))
                if isinstance(source_type, GenericType)
                else {}
            )
            target_bindings = self._mro_substitutions(source_symbol.name, substitutions).get(target_symbol.name, {})
            actual = tuple(target_bindings.get(name) for name in target_symbol.type_parameters)
            if isinstance(source_type, ClassType):
                return actual == target_type.arguments
            return len(actual) == len(target_type.arguments) and all(
                member is not None and can_assign(expected, member)
                for expected, member in zip(target_type.arguments, actual, strict=True)
            )
        if isinstance(source_type, ClassType) and isinstance(target_type, ClassType):
            return can_assign(target_type, source_type)
        if not (
            isinstance(source_type, ClassType)
            or isinstance(source_type, GenericType)
            and isinstance(source_type.base, ClassType)
        ) or not self._protocol_value_type(target_type):
            return False
        class_name = (
            source_type.name
            if isinstance(source_type, ClassType)
            else self._specialized_class_name(source_type.base.name, source_type.arguments)
        )
        protocol_name = self._protocol_global_name(target_type)
        if (protocol_name, class_name, self._protocol_instance_key(target_type)) in self._protocol_witness_globals:
            return True
        source_symbol = self._class_symbol_by_name(
            source_type.name if isinstance(source_type, ClassType) else source_type.base.name
        )
        if not isinstance(source_symbol, ClassSymbol):
            return False
        if isinstance(target_type, ProtocolType):
            return protocol_name in source_symbol.protocol_implementations
        implementation = (
            source_symbol.protocol_specializations.get(protocol_name, {}).get(source_type.arguments)
            if isinstance(source_type, GenericType)
            else None
        ) or source_symbol.protocol_implementations.get(protocol_name)
        return implementation == target_type

    def _junction_protocol_witness(self, class_type: SemanticType, protocol_type: SemanticType) -> ir.GlobalVariable:
        class_name = (
            class_type.name
            if isinstance(class_type, ClassType)
            else self._specialized_class_name(class_type.base.name, class_type.arguments)
        )
        protocol_name = self._protocol_global_name(protocol_type)
        instance_key = self._protocol_instance_key(protocol_type)
        witness = self._protocol_witness_globals.get((protocol_name, class_name, instance_key))
        if witness is None and isinstance(protocol_type, ProtocolType):
            matches = [
                candidate
                for (name, source_class, _), candidate in self._protocol_witness_globals.items()
                if name == protocol_name and source_class == class_name
            ]
            if len(matches) == 1:
                witness = matches[0]
        if witness is None:
            witness_type = self._protocol_witness_types.get(protocol_name)
            if witness_type is not None:
                global_name = f"sigil.witness.{protocol_name}.{class_name}.{instance_key}"
                witness = self.module.globals.get(global_name)
                if not isinstance(witness, ir.GlobalVariable):
                    witness = ir.GlobalVariable(self.module, witness_type, name=global_name)
                    witness.initializer = ir.Constant(witness_type, None)
                    witness.linkage = "internal"
                    witness.global_constant = True
                self._protocol_witness_globals[(protocol_name, class_name, instance_key)] = witness
        if witness is None:
            raise self._error(f"Class '{class_name}' has no witness for protocol '{protocol_type}'")
        return witness

    def _emit_junction_member_retype_callback(
        self, source_type: SemanticType, target_type: SemanticType, *, preserve_frozen: bool = False
    ) -> ir.Function:
        key = (source_type, target_type, preserve_frozen)
        if key in self._junction_retype_callbacks:
            return self._junction_retype_callbacks[key]
        pointer = ir.IntType(8).as_pointer()
        index = getattr(self, "_junction_retype_callback_index", 0)
        self._junction_retype_callback_index = index + 1
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer, pointer)),
            name=f".sigil.junction.retype.{index}",
        )
        self._junction_retype_callbacks[key] = callback
        builder = ir.IRBuilder(callback.append_basic_block("entry"))
        if source_type == target_type:
            copy = self._emit_type_ops_callbacks(target_type)[0]
            builder.call(copy, (callback.args[1], callback.args[0]))
            builder.ret_void()
            return callback
        source = builder.load(builder.bitcast(callback.args[0], self._llvm_type(source_type).as_pointer()))
        protocol_type = target_type
        while isinstance(protocol_type, OptionType):
            protocol_type = protocol_type.inner
        record_type = source_type
        while isinstance(record_type, OptionType):
            record_type = record_type.inner
        success_type = source_type.success if isinstance(source_type, ResultType) else None
        while isinstance(success_type, OptionType):
            success_type = success_type.inner
        protocol_success = target_type.success if isinstance(target_type, ResultType) else None
        while isinstance(protocol_success, OptionType):
            protocol_success = protocol_success.inner
        owns_protocol_snapshot = False
        owns_tuple_conversion = False
        if isinstance(source_type, IteratorType) and isinstance(target_type, IteratorType):
            element_convert = self._emit_junction_member_retype_callback(source_type.element, target_type.element)
            trampoline = ir.Function(
                self.module,
                ir.FunctionType(ir.IntType(8), (pointer, pointer, pointer, pointer)),
                name=f".sigil.junction.iterator.retype.{index}",
            )
            trampoline_builder = ir.IRBuilder(trampoline.append_basic_block("entry"))
            trampoline_builder.call(element_convert, (trampoline.args[2], trampoline.args[3]))
            trampoline_builder.ret(ir.Constant(ir.IntType(8), 1))
            runtime = self.module.globals.get("sigil_transform_iterator_new") or ir.Function(
                self.module, ir.FunctionType(pointer, (pointer,) * 6), name="sigil_transform_iterator_new"
            )
            converted = builder.call(
                runtime,
                (
                    source,
                    self._type_ops_descriptor(source_type.element).bitcast(pointer),
                    self._type_ops_descriptor(target_type.element).bitcast(pointer),
                    trampoline.bitcast(pointer),
                    ir.Constant(pointer, None),
                    ir.Constant(pointer, None),
                ),
            )
        elif isinstance(source_type, MapType) and isinstance(target_type, MapType):
            key_convert = (
                self._emit_junction_member_retype_callback(
                    source_type.key, target_type.key, preserve_frozen=preserve_frozen
                ).bitcast(pointer)
                if source_type.key != target_type.key
                else ir.Constant(pointer, None)
            )
            value_convert = (
                self._emit_junction_member_retype_callback(
                    source_type.value, target_type.value, preserve_frozen=preserve_frozen
                ).bitcast(pointer)
                if source_type.value != target_type.value
                else ir.Constant(pointer, None)
            )
            runtime_name = "sigil_map_retype_preserving" if preserve_frozen else "sigil_map_retype"
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module,
                ir.FunctionType(pointer, (pointer, pointer, pointer, pointer, pointer)),
                name=runtime_name,
            )
            converted = builder.call(
                runtime,
                (
                    source,
                    self._type_ops_descriptor(target_type.key).bitcast(pointer),
                    self._type_ops_descriptor(target_type.value).bitcast(pointer),
                    key_convert,
                    value_convert,
                ),
            )
        elif isinstance(source_type, ArrayType) and isinstance(target_type, ArrayType):
            convert = self._emit_junction_member_retype_callback(
                source_type.element, target_type.element, preserve_frozen=preserve_frozen
            )
            runtime_name = "sigil_array_retype_preserving" if preserve_frozen else "sigil_array_retype"
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(pointer, (pointer, pointer, pointer)), name=runtime_name
            )
            converted = builder.call(
                runtime,
                (source, self._type_ops_descriptor(target_type.element).bitcast(pointer), convert.bitcast(pointer)),
            )
        elif isinstance(source_type, CollectionType) and isinstance(target_type, CollectionType):
            convert = self._emit_junction_member_retype_callback(
                source_type.element, target_type.element, preserve_frozen=preserve_frozen
            )
            runtime_name = "sigil_set_retype" if source_type.name.startswith("set[") else "sigil_list_retype"
            if preserve_frozen:
                runtime_name += "_preserving"
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(pointer, (pointer, pointer, pointer)), name=runtime_name
            )
            converted = builder.call(
                runtime,
                (
                    source,
                    self._type_ops_descriptor(target_type.element).bitcast(pointer),
                    convert.bitcast(pointer),
                ),
            )
        elif (
            isinstance(source_type, ResultType)
            and isinstance(target_type, ResultType)
            and (
                self._protocol_value_type(protocol_success)  # type: ignore[attr-defined]
                and (
                    isinstance(success_type, RecordType)
                    or isinstance(success_type, GenericType)
                    and isinstance(success_type.base, RecordType)
                )
                or self._protocol_value_type(target_type.error)  # type: ignore[attr-defined]
                and (
                    isinstance(source_type.error, RecordType)
                    or isinstance(source_type.error, GenericType)
                    and isinstance(source_type.error.base, RecordType)
                )
            )
        ):
            success_callback = self._emit_junction_member_retype_callback(
                source_type.success, target_type.success, preserve_frozen=preserve_frozen
            )
            error_callback = self._emit_junction_member_retype_callback(
                source_type.error, target_type.error, preserve_frozen=preserve_frozen
            )
            tag = builder.extract_value(source, 0)
            success_block = callback.append_basic_block("record_result_success")
            error_block = callback.append_basic_block("record_result_error")
            merge_block = callback.append_basic_block("record_result_merge")
            builder.cbranch(builder.icmp_unsigned("==", tag, ir.Constant(tag.type, 1)), success_block, error_block)
            incoming = []
            for block, index, source_kind, target_kind, convert in (
                (success_block, 1, source_type.success, target_type.success, success_callback),
                (error_block, 2, source_type.error, target_type.error, error_callback),
            ):
                builder.position_at_end(block)
                source_slot = builder.alloca(self._llvm_type(source_kind))
                target_slot = builder.alloca(self._llvm_type(target_kind))
                builder.store(builder.extract_value(source, index), source_slot)
                builder.call(convert, (builder.bitcast(source_slot, pointer), builder.bitcast(target_slot, pointer)))
                result = ir.Constant(self._llvm_type(target_type), None)
                result = builder.insert_value(result, tag, 0)
                result = builder.insert_value(result, builder.load(target_slot), index)
                incoming.append((result, builder.block))
                builder.branch(merge_block)
            builder.position_at_end(merge_block)
            converted = builder.phi(self._llvm_type(target_type))
            for result, block in incoming:
                converted.add_incoming(result, block)
            owns_tuple_conversion = True
        elif (
            isinstance(source_type, ResultType)
            and isinstance(target_type, ResultType)
            and self._protocol_value_type(protocol_success)
            and (
                isinstance(success_type, ClassType)
                or isinstance(success_type, GenericType)
                and isinstance(success_type.base, ClassType)
            )
        ):
            success_block = callback.append_basic_block("success")
            error_block = callback.append_basic_block("error")
            merge_block = callback.append_basic_block("merge")
            tag = builder.extract_value(source, 0)
            builder.cbranch(builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), success_block, error_block)

            builder.position_at_end(success_block)
            data = builder.extract_value(source, 1)
            source_payload = source_type.success
            target_payload = target_type.success
            option_layers: list[tuple[OptionType, ir.Value]] = []
            while isinstance(source_payload, OptionType) and isinstance(target_payload, OptionType):
                option_layers.append((target_payload, builder.extract_value(data, 0)))
                data = builder.extract_value(data, 1)
                source_payload = source_payload.inner
                target_payload = target_payload.inner
            witness = self._junction_protocol_witness(source_payload, target_payload)
            protocol = ir.Constant(self._llvm_type(target_payload), None)
            protocol = builder.insert_value(protocol, builder.bitcast(data, pointer), 0)
            protocol = builder.insert_value(protocol, witness, 1)
            for layer_type, present in reversed(option_layers):
                option = ir.Constant(self._llvm_type(layer_type), None)
                option = builder.insert_value(option, present, 0)
                protocol = builder.insert_value(option, protocol, 1)
            success = ir.Constant(self._llvm_type(target_type), None)
            success = builder.insert_value(success, ir.Constant(ir.IntType(8), 1), 0)
            success = builder.insert_value(success, protocol, 1)
            builder.branch(merge_block)

            builder.position_at_end(error_block)
            error = builder.extract_value(source, 2)
            error = self._coerce_junction_argument(builder, error, source_type.error, target_type.error)
            failure = ir.Constant(self._llvm_type(target_type), None)
            failure = builder.insert_value(failure, error, 2)
            builder.branch(merge_block)

            builder.position_at_end(merge_block)
            converted = builder.phi(self._llvm_type(target_type))
            converted.add_incoming(success, success_block)
            converted.add_incoming(failure, error_block)
        elif (
            isinstance(source_type, OptionType)
            and isinstance(target_type, OptionType)
            and (
                isinstance(record_type, RecordType)
                or isinstance(record_type, GenericType)
                and isinstance(record_type.base, RecordType)
            )
            and self._protocol_value_type(protocol_type)  # type: ignore[attr-defined]
        ):
            convert = self._emit_junction_member_retype_callback(
                source_type.inner, target_type.inner, preserve_frozen=preserve_frozen
            )
            source_slot = builder.alloca(self._llvm_type(source_type.inner))
            target_slot = builder.alloca(self._llvm_type(target_type.inner))
            some = callback.append_basic_block("record_option_some")
            none = callback.append_basic_block("record_option_none")
            merge = callback.append_basic_block("record_option_merge")
            present = builder.extract_value(source, 0)
            builder.cbranch(present, some, none)
            builder.position_at_end(some)
            builder.store(builder.extract_value(source, 1), source_slot)
            builder.call(convert, (builder.bitcast(source_slot, pointer), builder.bitcast(target_slot, pointer)))
            option = ir.Constant(self._llvm_type(target_type), None)
            option = builder.insert_value(option, present, 0)
            option = builder.insert_value(option, builder.load(target_slot), 1)
            some_end = builder.block
            builder.branch(merge)
            builder.position_at_end(none)
            none_end = builder.block
            builder.branch(merge)
            builder.position_at_end(merge)
            converted = builder.phi(self._llvm_type(target_type))
            converted.add_incoming(option, some_end)
            converted.add_incoming(ir.Constant(self._llvm_type(target_type), None), none_end)
            owns_tuple_conversion = True
        elif self._protocol_value_type(protocol_type) and (  # type: ignore[attr-defined]
            isinstance(source_type, RecordType)
            or isinstance(source_type, GenericType)
            and isinstance(source_type.base, RecordType)
        ):
            node = ASTNode(type=ASTType.IDENTIFIER, value="$record_retype")
            self._analysis["node_types"][id(node)] = source_type  # type: ignore[attr-defined]
            previous_builder, previous_defaults = self._builder, self._default_values  # type: ignore[has-type]
            self._builder = builder
            self._default_values = {**previous_defaults, str(node.value): source}
            try:
                converted = self._emit_protocol_value(node, protocol_type)  # type: ignore[attr-defined]
                builder = self._builder
                owns_protocol_snapshot = True
            finally:
                self._builder, self._default_values = previous_builder, previous_defaults
                self._analysis["node_types"].pop(id(node), None)  # type: ignore[attr-defined]
        elif self._protocol_value_type(protocol_type):
            class_type = source_type
            payload = source
            option_layers = []
            option_type = target_type
            while isinstance(option_type, OptionType) and isinstance(class_type, OptionType):
                option_layers.append((option_type, builder.extract_value(payload, 0)))
                payload = builder.extract_value(payload, 1)
                option_type = option_type.inner
                class_type = class_type.inner
            if not option_layers and isinstance(class_type, (ClassType, GenericType)):
                payload = self._snapshot_typeops_value(payload, class_type, builder)  # type: ignore[attr-defined]
                thaw = self.module.globals.get("sigil_class_thaw_owned_snapshot") or ir.Function(
                    self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_class_thaw_owned_snapshot"
                )
                builder.call(thaw, (builder.bitcast(payload, pointer),))
                owns_protocol_snapshot = True
            witness = self._junction_protocol_witness(class_type, protocol_type)
            converted = ir.Constant(self._llvm_type(protocol_type), None)
            converted = builder.insert_value(converted, builder.bitcast(payload, pointer), 0)
            converted = builder.insert_value(converted, witness, 1)
            for layer_type, present in reversed(option_layers):
                option = ir.Constant(self._llvm_type(layer_type), None)
                option = builder.insert_value(option, present, 0)
                converted = builder.insert_value(option, converted, 1)
        elif (
            isinstance(source_type, TupleType)
            and isinstance(target_type, TupleType)
            and not source_type.variadic
            and target_type.variadic
        ):
            previous_builder = self._builder
            self._builder = builder
            try:
                converted = self._fixed_to_variadic_tuple(source, source_type, target_type)  # type: ignore[attr-defined]
                builder = self._builder
                owns_tuple_conversion = True
            finally:
                self._builder = previous_builder
        elif source_type != target_type and (
            isinstance(target_type, OptionType)
            or isinstance(source_type, ResultType)
            and isinstance(target_type, ResultType)
            or isinstance(source_type, TupleType)
            and isinstance(target_type, TupleType)
            and source_type.variadic == target_type.variadic
            or isinstance(source_type, GenericType)
            and isinstance(target_type, GenericType)
            and isinstance(source_type.base, RecordType)
            and source_type.base == target_type.base
        ):
            previous_builder = self._builder
            self._builder = builder
            try:
                converted = self._prepare_destructuring_assignment_value(source, source_type, target_type)  # type: ignore[attr-defined]
                builder = self._builder
                owns_tuple_conversion = True
            finally:
                self._builder = previous_builder
        elif isinstance(source_type, JunctionType) and isinstance(target_type, JunctionType):
            previous_builder = self._builder
            self._builder = builder
            try:
                converted = self._emit_junction_retype(source, source_type, target_type)
            finally:
                self._builder = previous_builder
        else:
            converted = self._coerce_junction_argument(builder, source, source_type, target_type)
        if target_type == STRING:
            converted = self._snapshot_typeops_value(converted, target_type, builder)  # type: ignore[attr-defined]
        if isinstance(target_type, OptionType) and self._type_ops_copy_owns(target_type) and not owns_tuple_conversion:
            converted = self._snapshot_typeops_value(converted, target_type, builder)  # type: ignore[attr-defined]
        if (
            isinstance(target_type, ResultType)
            and not owns_tuple_conversion
            and (self._type_ops_copy_owns(target_type) or STRING in {target_type.success, target_type.error})
        ):
            converted = self._snapshot_typeops_value(converted, target_type, builder)  # type: ignore[attr-defined]
        if isinstance(target_type, TupleType) and not owns_tuple_conversion:
            converted = self._snapshot_typeops_value(converted, target_type, builder)  # type: ignore[attr-defined]
        if (
            (
                isinstance(source_type, ClassType)
                or isinstance(source_type, GenericType)
                and isinstance(source_type.base, ClassType)
            )
            and not owns_protocol_snapshot
            and (
                isinstance(target_type, ClassType)
                or isinstance(target_type, GenericType)
                and isinstance(target_type.base, ClassType)
                or self._protocol_value_type(target_type)
            )
        ):
            retain = self.module.globals.get("sigil_class_retain") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_class_retain"
            )
            builder.call(retain, (builder.bitcast(source, pointer),))
        if target_type == COMPLEX:
            malloc = self.module.globals.get("malloc") or ir.Function(
                self.module, ir.FunctionType(pointer, (ir.IntType(64),)), name="malloc"
            )
            allocation = builder.call(malloc, (ir.Constant(ir.IntType(64), 16),))
            missing = builder.icmp_unsigned("==", allocation, ir.Constant(pointer, None))
            failed = callback.append_basic_block("allocation_failed")
            ready = callback.append_basic_block("allocation_ready")
            builder.cbranch(missing, failed, ready)
            failure_builder = ir.IRBuilder(failed)
            abort = self.module.globals.get("abort") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="abort"
            )
            failure_builder.call(abort, ())
            failure_builder.unreachable()
            builder.position_at_end(ready)
            heap_value = builder.bitcast(allocation, self._complex_type.as_pointer())
            builder.store(builder.load(converted), heap_value)
            converted = heap_value
        builder.store(converted, builder.bitcast(callback.args[1], self._llvm_type(target_type).as_pointer()))
        builder.ret_void()
        return callback

    def _emit_junction_values(self, mode: str, members: list[tuple[ir.Value, SemanticType, bool]]) -> ir.Value:
        pointer = ir.IntType(8).as_pointer()
        input_type = self.module.context.get_identified_type("sigil.junction_input")
        if input_type.is_opaque:
            input_type.set_body(pointer, pointer, pointer, pointer)
        items = None
        if members:
            item_array_type = ir.ArrayType(input_type, len(members))
            items = self._entry_alloca(item_array_type, "junction_input_items")
            for index, (value, member_type, _) in enumerate(members):
                descriptor = self._junction_type_ops_descriptor(member_type)
                printer = self._junction_print_callback(member_type)
                value_slot = self._entry_alloca(
                    ir.IntType(8) if member_type == NONE else self._llvm_type(member_type), "junction_member_value"
                )
                self._builder.store(value, value_slot)
                entry = ir.Constant(input_type, None)
                entry = self._builder.insert_value(entry, descriptor.bitcast(pointer), 0)
                entry = self._builder.insert_value(entry, self._emit_string(str(member_type)), 1)
                entry = self._builder.insert_value(entry, self._void_pointer(value_slot), 2)
                entry = self._builder.insert_value(
                    entry, printer.bitcast(pointer) if printer is not None else ir.Constant(pointer, None), 3
                )
                item_pointer = self._builder.gep(
                    items,
                    [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)],
                    inbounds=True,
                )
                self._builder.store(entry, item_pointer)

        runtime = self.module.globals.get("sigil_junction_new") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (ir.IntType(8), pointer, ir.IntType(64))),
            name="sigil_junction_new",
        )
        mode_value = ir.Constant(ir.IntType(8), int(mode == "all"))
        item_pointer = self._void_pointer(items) if items is not None else ir.Constant(pointer, None)
        junction = self._builder.call(runtime, (mode_value, item_pointer, ir.Constant(ir.IntType(64), len(members))))
        for value, member_type, release in members:
            if release:
                if any(tracked_value is value for tracked_value, _ in getattr(self, "_expression_temporaries", ())):
                    self._release_expression_temporary(value, member_type)
                else:
                    self._release_managed(value, member_type)
        return junction

    def _emit_builtin_print(self, node: ASTNode) -> ir.Value:
        spread_arguments = node.metadata.get("builtin_spread_arguments")
        if spread_arguments is not None:
            argument_type = self._node_semantic_type(spread_arguments[0])  # type: ignore[attr-defined]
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
            self._analysis["node_types"][id(argument)] = argument_type  # type: ignore[attr-defined]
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
        semantic_type = self._node_semantic_type(node.children[0])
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

    def _managed_runtime(self, semantic_type, operation: str):
        if isinstance(semantic_type, JunctionType):
            name = f"sigil_junction_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
            return self.module.globals.get(name) or ir.Function(self.module, function_type, name=name)
        return super()._managed_runtime(semantic_type, operation)

    def _managed_value_needs_traversal(self, semantic_type) -> bool:
        if isinstance(semantic_type, JunctionType):
            return True
        return super()._managed_value_needs_traversal(semantic_type)

    def _track_managed_local(self, slot, semantic_type) -> None:
        if isinstance(semantic_type, JunctionType):
            self._option_locals.append((slot, semantic_type))
            return
        super()._track_managed_local(slot, semantic_type)
