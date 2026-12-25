"""Lower irrefutable destructuring bindings."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    COMPLEX,
    NONE,
    ArrayType,
    ClassType,
    CollectionType,
    GenericType,
    IteratorType,
    JunctionType,
    MapType,
    OptionType,
    RangeType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    UnionType,
)
from src.codegen.record_cells import RecordCellType
from src.parser.schema import ASTNode, ASTType

if TYPE_CHECKING:
    from src.codegen.codegen import CodeGenerator


class DestructuringCodegenMixin:
    def _emit_safe_member(self: CodeGenerator, node: ASTNode, semantic_type):  # type: ignore[misc]
        receiver = node.children[0]
        receiver_type = self._substitute_type(self._node_semantic_type(receiver), self._type_substitutions)
        if not isinstance(receiver_type, OptionType):
            raise self._error("Safe member receiver must be Option")
        option = self._emit_expression(receiver)
        receiver_owned = not self._junction_expression_is_borrowed(receiver) or self._member_access_returns_call(
            receiver
        )
        if not receiver_owned:
            option = self._acquire_value(option, receiver_type)
        if not any(value is option for value, _ in getattr(self, "_expression_temporaries", ())):
            self._track_expression_temporary(option, receiver_type)
        present = self._builder.extract_value(option, 0)
        function = self._builder.function
        some = function.append_basic_block("safe_member_some")
        none = function.append_basic_block("safe_member_none")
        merge = function.append_basic_block("safe_member_merge")
        self._builder.cbranch(present, some, none)
        self._builder.position_at_end(some)
        temporary_start = len(getattr(self, "_expression_temporaries", ()))
        access = node.metadata["safe_member_access"]
        payload = self._builder.extract_value(option, 1)
        by_name = "method_value" in access.metadata  # A match reads the receiver, `user?.show` without a call.
        if (
            by_name
            or access.metadata.get("junction_scalar_receiver_distributed")
            or access.metadata.get("junction_member_plan")
        ):
            slot = self._entry_alloca(payload.type, "safe_receiver")
            self._builder.store(payload, slot)
            name = "$safe_receiver" if by_name else str(access.value)
            previous_local = self._locals.get(name)
            previous_type = self._local_semantic_types.get(name)
            self._locals[name] = slot
            self._local_semantic_types[name] = receiver_type.inner
            try:
                member = self._emit_expression(access)
            finally:
                if previous_local is None:
                    self._locals.pop(name, None)
                else:
                    self._locals[name] = previous_local
                if previous_type is None:
                    self._local_semantic_types.pop(name, None)
                else:
                    self._local_semantic_types[name] = previous_type
        else:
            member = self._emit_member_access(access, payload, receiver_type.inner, borrowed_result=True)
        member_type = self._substitute_type(self._node_semantic_type(access), self._type_substitutions)
        if isinstance(member_type, OptionType):
            result_some = self._acquire_value(member, member_type)
        else:
            owned = ir.Constant(ir.IntType(8), 0) if member_type == NONE else self._acquire_value(member, member_type)
            result_some = ir.Constant(self._llvm_type(semantic_type), None)
            result_some = self._builder.insert_value(result_some, ir.Constant(ir.IntType(1), 1), 0)
            result_some = self._builder.insert_value(result_some, owned, 1)
        if access.metadata.get("owned_typeops_result"):
            self._release_expression_temporary(member, member_type)
        elif node.children[1].type == ASTType.CALL_EXPRESSION or access.metadata.get("junction_member_plan"):
            if self._type_ops_contains_complex(member_type):
                self._release_typeops_value(member, member_type)
            else:
                self._release_managed(member, member_type)
        for temporary, kind in reversed(getattr(self, "_expression_temporaries", [])[temporary_start:]):
            self._release_expression_temporary(temporary, kind)
        some_end = self._builder.block
        self._builder.branch(merge)
        self._builder.position_at_end(none)
        result_none = ir.Constant(self._llvm_type(semantic_type), None)
        none_end = self._builder.block
        self._builder.branch(merge)
        self._builder.position_at_end(merge)
        result = self._builder.phi(self._llvm_type(semantic_type), name="safe_member_value")
        result.add_incoming(result_some, some_end)
        result.add_incoming(result_none, none_end)
        self._release_expression_temporary(option, receiver_type)
        return self._mark_owned_typeops_result(node, result)

    def _emit_coalesce(self: CodeGenerator, node: ASTNode, semantic_type):  # type: ignore[misc]
        function = self._builder.function
        frames = []
        while True:
            left, right = node.children
            option_type = self._substitute_type(self._node_semantic_type(left), self._type_substitutions)
            option = self._emit_expression(left)
            present = self._builder.extract_value(option, 0)
            some_block = function.append_basic_block("coalesce_some")
            none_block = function.append_basic_block("coalesce_none")
            merge = function.append_basic_block("coalesce_merge")
            self._builder.cbranch(present, some_block, none_block)
            self._builder.position_at_end(some_block)
            payload = self._acquire_value(self._builder.extract_value(option, 1), semantic_type)
            some_end = self._builder.block
            self._builder.branch(merge)
            self._builder.position_at_end(none_block)
            temporary_start = len(getattr(self, "_expression_temporaries", ()))
            source_type = self._substitute_type(self._node_semantic_type(right), self._type_substitutions)
            frames.append(
                (node, semantic_type, option, option_type, payload, some_end, merge, temporary_start, source_type)
            )
            emission_type = self._coalesce_fallback_type(source_type, semantic_type)
            if right.type != ASTType.COALESCE_EXPRESSION or emission_type != source_type:
                fallback = self._emit_expression(right, emission_type)
                break
            node, semantic_type = right, source_type
        for (
            node,
            semantic_type,
            option,
            option_type,
            payload,
            some_end,
            merge,
            temporary_start,
            source_type,
        ) in reversed(frames):
            left, right = node.children
            acquired_fallback = self._own_coalesce_fallback(right, fallback, source_type, semantic_type)
            for temporary, kind in reversed(getattr(self, "_expression_temporaries", [])[temporary_start:]):
                self._release_expression_temporary(temporary, kind)
            none_end = self._builder.block
            self._builder.branch(merge)
            self._builder.position_at_end(merge)
            result = self._builder.phi(self._result_payload_llvm_type(semantic_type), name="coalesce_value")
            result.add_incoming(payload, some_end)
            result.add_incoming(acquired_fallback, none_end)
            if left.metadata.get("owned_typeops_result"):
                self._release_expression_temporary(option, option_type)
            elif self._member_access_returns_call(left) or left.type not in {
                ASTType.IDENTIFIER,
                ASTType.CLASS_MEMBER_ACCESS,
                ASTType.ASSIGNMENT_EXPRESSION,
            }:
                self._release_managed(option, option_type)
            fallback = self._mark_owned_typeops_result(node, result)
        return fallback

    @staticmethod
    def _coalesce_fallback_type(source_type, semantic_type):
        return (
            source_type
            if isinstance(source_type, OptionType)
            and isinstance(semantic_type, OptionType)
            and source_type != semantic_type
            or source_type == NONE
            and isinstance(semantic_type, OptionType)
            or isinstance(source_type, (CollectionType, MapType, ArrayType, TupleType, ResultType))
            and isinstance(semantic_type, OptionType)
            or isinstance(source_type, CollectionType)
            and isinstance(semantic_type, CollectionType)
            and source_type != semantic_type
            or isinstance(source_type, MapType)
            and isinstance(semantic_type, MapType)
            and source_type != semantic_type
            or isinstance(source_type, ArrayType)
            and isinstance(semantic_type, ArrayType)
            and source_type != semantic_type
            or isinstance(source_type, ResultType)
            and isinstance(semantic_type, ResultType)
            and source_type != semantic_type
            or isinstance(semantic_type, UnionType)
            and source_type != semantic_type
            else semantic_type
        )

    def _own_coalesce_fallback(self: CodeGenerator, right_node, fallback, source_type, semantic_type):  # type: ignore[misc]
        if source_type == NONE and isinstance(semantic_type, OptionType):
            acquired_fallback = ir.Constant(self._llvm_type(semantic_type), None)
            release_type = source_type
        elif source_type == NONE and isinstance(fallback.type, ir.VoidType):
            acquired_fallback = ir.Constant(ir.IntType(8), 0)
            release_type = source_type
        elif fallback.type == self._llvm_type(source_type) and source_type != semantic_type:
            acquired_fallback = self._prepare_destructuring_assignment_value(fallback, source_type, semantic_type)
            release_type = source_type
        else:
            fallback = self._coerce_option_payload(fallback, semantic_type, node=right_node, source_type=source_type)
            acquired_fallback = self._acquire_value(fallback, semantic_type)
            release_type = semantic_type
        if right_node.metadata.get("owned_typeops_result"):
            self._release_expression_temporary(fallback, release_type)
        elif self._member_access_returns_call(right_node) or right_node.type not in {
            ASTType.IDENTIFIER,
            ASTType.CLASS_MEMBER_ACCESS,
            ASTType.ASSIGNMENT_EXPRESSION,
        }:
            if self._is_raw_typeops_literal(right_node):
                self._release_raw_typeops_argument(right_node, fallback, release_type)
            else:
                self._release_managed(fallback, release_type)
        return acquired_fallback

    def _emit_destructuring(self: CodeGenerator, node: ASTNode) -> None:  # type: ignore[misc]
        source, pattern = node.children
        assignment = node.type == ASTType.DESTRUCTURING_ASSIGNMENT
        source_type = cast(
            SemanticType, self._substitute_type(self._node_semantic_type(source), self._type_substitutions)
        )
        slots: dict[str, ir.Value] = {}
        targets: list[tuple[str, ASTNode]] = []
        if not self._module_initializing or assignment:

            def prepare(pattern: ASTNode) -> None:
                if pattern.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN} and pattern.value != "_":
                    name = str(pattern.value)
                    semantic_type = self._substitute_type(
                        pattern.metadata["resolved_symbol"].type
                        if assignment
                        else self._analysis["node_types"][id(pattern)],
                        self._type_substitutions,
                    )
                    llvm_type = self._result_payload_llvm_type(semantic_type)
                    slot = self._entry_alloca(llvm_type, name)
                    self._builder.store(ir.Constant(llvm_type, None), slot)
                    slots[name] = slot
                    if assignment:
                        targets.append((name, pattern))
                else:
                    for child in pattern.children:
                        prepare(child)

            prepare(pattern)
        if (
            pattern.type in {ASTType.STRUCT_PATTERN, ASTType.TUPLE_PATTERN}
            and source.type == ASTType.CLASS_MEMBER_ACCESS
            and not self._member_access_returns_call(source)
            and not source.metadata.get("scalar_temporary_receiver")
        ):
            value = self._emit_member_access(source, borrowed_result=True)
        else:
            value = self._emit_expression(source, source_type)
        base_type = source_type.base if isinstance(source_type, GenericType) else source_type
        transfer = (
            not assignment
            and not isinstance(base_type, ClassType)
            and not (isinstance(source_type, TupleType) and source_type.variadic)
            and bool(source.metadata.get("owned_typeops_result"))
        )
        remaining = self._bind_destructuring(
            pattern, value, source_type, slots, transfer=transfer, assignment=assignment
        )
        getattr(self, "_pending_tuple_owners", {}).pop(id(source), None)
        if transfer:
            self._forget_expression_temporary(value)
            if self._type_ops_contains_complex(source_type):
                self._release_typeops_value(remaining, source_type)
            else:
                self._release_managed(remaining, source_type)
            return
        if source.type == ASTType.CUSTOM_NUMERIC_LITERAL:
            source = source.metadata["expanded_expression"]
        if not self._junction_expression_is_borrowed(source) or self._member_access_returns_call(source):
            if source.type == ASTType.RECORD_LITERAL:
                self._release_raw_typeops_argument(source, value, source_type)
            elif self._is_raw_typeops_literal(source) and self._type_ops_contains_complex(source_type):
                self._release_raw_typeops_argument(source, value, source_type)
            elif source_type == COMPLEX and not source.metadata.get("owned_typeops_result"):
                self._release_managed(value, source_type)
            else:
                self._release_expression_temporary(value, source_type)
        if assignment:
            replaced = []
            for name, leaf in targets:
                symbol = leaf.metadata["resolved_symbol"]
                target_type = self._substitute_type(symbol.type, self._type_substitutions)
                target = self._locals.get(name)
                if target is None and name in self._active_captures:
                    environment, _, index = self._active_captures[name]
                    target = self._builder.gep(
                        environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
                    )
                if target is None and symbol.codegen_name:
                    target = self.module.globals.get(symbol.codegen_name)
                    if target is None:
                        target = ir.GlobalVariable(self.module, self._llvm_type(target_type), name=symbol.codegen_name)
                if target is None:
                    raise self._error(f"Cannot assign unresolved identifier '{name}'")
                replaced.append((self._builder.load(target, name="destructuring_old_value"), target_type))
                self._builder.store(self._builder.load(slots[name]), target)
            for old, target_type in replaced:
                if self._type_ops_contains_complex(target_type):
                    self._release_typeops_value(old, target_type)
                else:
                    self._release_managed(old, target_type)

    def _value_conversion_allocates(self, source_type: object, target_type: object) -> bool:
        """Report conversions that build new storage, so a pointer cast cannot express them."""
        if source_type == target_type or source_type == NONE or self._has_unknown(source_type):  # type: ignore[attr-defined]
            return False
        if isinstance(target_type, OptionType):
            return self._value_conversion_allocates(
                source_type.inner if isinstance(source_type, OptionType) else source_type, target_type.inner
            )
        if isinstance(source_type, ResultType) and isinstance(target_type, ResultType):
            return self._value_conversion_allocates(
                source_type.success, target_type.success
            ) or self._value_conversion_allocates(source_type.error, target_type.error)
        if isinstance(source_type, GenericType) and isinstance(target_type, GenericType):
            return isinstance(source_type.base, RecordType) and source_type.base == target_type.base
        return any(
            isinstance(source_type, kind) and isinstance(target_type, kind)
            for kind in (CollectionType, ArrayType, MapType, TupleType)
        )

    def _prepare_destructuring_assignment_value(  # type: ignore[misc]
        self: CodeGenerator, value: ir.Value, source_type: SemanticType, target_type: SemanticType
    ) -> ir.Value:
        if source_type != target_type and isinstance(source_type, UnionType):
            return self._map_union_value(
                value,
                source_type,
                target_type,
                lambda payload, member: self._prepare_destructuring_assignment_value(payload, member, target_type),
            )
        if source_type != target_type and isinstance(target_type, UnionType):
            member = self._union_member_for(source_type, target_type)
            if member is None:
                raise self._error(f"Cannot convert '{source_type}' to '{target_type}'")
            payload = self._prepare_destructuring_assignment_value(value, source_type, member)
            boxed = self._box_union_value(payload, member, target_type)
            if member == COMPLEX:
                # The union copies the parts of its own complex reference.
                self._release_typeops_value(payload, COMPLEX)
            return boxed
        if self._protocol_value_type(target_type) and (
            isinstance(source_type, RecordType)
            or isinstance(source_type, GenericType)
            and isinstance(source_type.base, RecordType)
            or self._protocol_value_type(source_type)
            and source_type != target_type
        ):
            source_slot = self._entry_alloca(value.type, "assignment_record_source")
            target_slot = self._entry_alloca(self._llvm_type(target_type), "assignment_protocol_target")
            self._builder.store(value, source_slot)
            convert = self._emit_junction_member_retype_callback(source_type, target_type, preserve_frozen=True)
            self._builder.call(convert, (self._void_pointer(source_slot), self._void_pointer(target_slot)))
            return self._builder.load(target_slot)
        if (
            isinstance(source_type, GenericType)
            and isinstance(target_type, GenericType)
            and isinstance(source_type.base, RecordType)
            and source_type.base == target_type.base
            and source_type != target_type
        ):
            source_layout = self._record_layout_name(source_type)
            target_layout = self._record_layout_name(target_type)
            source_fields = cast(dict[str, SemanticType], self._record_field_types[source_layout])
            target_fields = cast(dict[str, SemanticType], self._record_field_types[target_layout])
            converted = ir.Constant(self._llvm_type(target_type), None)
            for name, target_kind in target_fields.items():
                source_field = self._record_field(value, source_layout, name)
                target_field = self._prepare_destructuring_assignment_value(
                    source_field, source_fields[name], target_kind
                )
                converted = self._with_record_field(converted, target_layout, name, target_field)
            return converted
        if (
            isinstance(source_type, JunctionType)
            and isinstance(target_type, JunctionType)
            and source_type != target_type
        ):
            return self._emit_junction_retype(value, source_type, target_type)
        if isinstance(source_type, ResultType) and isinstance(target_type, ResultType) and source_type != target_type:
            tag = self._builder.extract_value(value, 0)
            function = self._builder.function
            success = function.append_basic_block("assignment_result_success")
            error = function.append_basic_block("assignment_result_error")
            merge = function.append_basic_block("assignment_result_merge")
            self._builder.cbranch(self._builder.icmp_unsigned("==", tag, ir.Constant(tag.type, 1)), success, error)
            incoming = []
            for block, index, source_kind, target_kind in (
                (success, 1, source_type.success, target_type.success),
                (error, 2, source_type.error, target_type.error),
            ):
                self._builder.position_at_end(block)
                payload = self._builder.extract_value(value, index)
                payload = self._prepare_destructuring_assignment_value(payload, source_kind, target_kind)
                converted = ir.Constant(self._llvm_type(target_type), None)
                converted = self._builder.insert_value(converted, tag, 0)
                converted = self._builder.insert_value(converted, payload, index)
                incoming.append((converted, self._builder.block))
                self._builder.branch(merge)
            self._builder.position_at_end(merge)
            result = self._builder.phi(self._llvm_type(target_type))
            for converted, block in incoming:
                result.add_incoming(converted, block)
            return result
        if isinstance(source_type, OptionType) and isinstance(target_type, OptionType) and source_type != target_type:
            present = self._builder.extract_value(value, 0)
            function = self._builder.function
            some = function.append_basic_block("assignment_option_some")
            none = function.append_basic_block("assignment_option_none")
            merge = function.append_basic_block("assignment_option_merge")
            self._builder.cbranch(present, some, none)
            self._builder.position_at_end(some)
            payload = self._builder.extract_value(value, 1)
            payload = self._prepare_destructuring_assignment_value(payload, source_type.inner, target_type.inner)
            converted = ir.Constant(self._llvm_type(target_type), None)
            converted = self._builder.insert_value(converted, present, 0)
            converted = self._builder.insert_value(converted, payload, 1)
            some_end = self._builder.block
            self._builder.branch(merge)
            self._builder.position_at_end(none)
            none_end = self._builder.block
            self._builder.branch(merge)
            self._builder.position_at_end(merge)
            result = self._builder.phi(self._llvm_type(target_type))
            result.add_incoming(converted, some_end)
            result.add_incoming(ir.Constant(self._llvm_type(target_type), None), none_end)
            return result
        if isinstance(target_type, OptionType) and not isinstance(source_type, OptionType) and source_type != NONE:
            payload = self._prepare_destructuring_assignment_value(value, source_type, target_type.inner)
            result = ir.Constant(self._llvm_type(target_type), None)
            result = self._builder.insert_value(result, ir.Constant(ir.IntType(1), 1), 0)
            return self._builder.insert_value(result, payload, 1)
        if (
            isinstance(source_type, TupleType)
            and isinstance(target_type, TupleType)
            and not source_type.variadic
            and source_type != target_type
        ):
            # The conversion of one element can drop the tuple from its variable before the next.
            held = self._calls_method(source_type, "equals")
            if held:
                self._retain_managed(value, source_type)
            if target_type.variadic:
                result = self._fixed_to_variadic_tuple(value, source_type, target_type)
            else:
                result = ir.Constant(self._llvm_type(target_type), None)
                for index, (source_element, target_element) in enumerate(
                    zip(source_type.elements, target_type.elements, strict=True)
                ):
                    item = self._builder.extract_value(value, index)
                    item = self._prepare_destructuring_assignment_value(item, source_element, target_element)
                    result = self._builder.insert_value(result, item, index)
            if held:
                self._release_managed(value, source_type)
            return result
        source_item_type: SemanticType | None = None
        target_item_type: SemanticType | None = None
        if (
            isinstance(target_type, CollectionType)
            and isinstance(source_type, CollectionType)
            and target_type.name.startswith("list[")
            and source_type.name.startswith("list[")
            and target_type.element != source_type.element
        ):
            source_item_type, target_item_type = source_type.element, target_type.element
        elif (
            isinstance(target_type, TupleType)
            and target_type.variadic
            and isinstance(source_type, TupleType)
            and source_type.variadic
            and source_type.elements[0] != target_type.elements[0]
        ):
            source_item_type, target_item_type = source_type.elements[0], target_type.elements[0]
        if source_item_type is not None and target_item_type is not None:
            pointer = ir.IntType(8).as_pointer()
            runtime = self.module.globals.get("sigil_list_retype_preserving") or ir.Function(
                self.module,
                ir.FunctionType(pointer, (pointer, pointer, pointer)),
                name="sigil_list_retype_preserving",
            )
            convert = self._emit_junction_member_retype_callback(
                source_item_type, target_item_type, preserve_frozen=True
            )
            return self._builder.call(
                runtime,
                (
                    value,
                    self._type_ops_descriptor(target_item_type, allow_complex=True).bitcast(pointer),
                    convert.bitcast(pointer),
                ),
            )
        if source_type != target_type and (
            isinstance(source_type, MapType)
            and isinstance(target_type, MapType)
            or isinstance(source_type, ArrayType)
            and isinstance(target_type, ArrayType)
            or isinstance(source_type, IteratorType)
            and isinstance(target_type, IteratorType)
            or isinstance(source_type, CollectionType)
            and isinstance(target_type, CollectionType)
            and source_type.name.startswith("set[")
            and target_type.name.startswith("set[")
        ):
            source_slot = self._entry_alloca(value.type, "assignment_retype_source")
            target_slot = self._entry_alloca(self._llvm_type(target_type), "assignment_retype_target")
            self._builder.store(value, source_slot)
            convert = self._emit_junction_member_retype_callback(source_type, target_type, preserve_frozen=True)
            self._builder.call(convert, (self._void_pointer(source_slot), self._void_pointer(target_slot)))
            return self._builder.load(target_slot)
        if isinstance(source_type, RangeType) and isinstance(target_type, RangeType) and source_type != target_type:
            source = self._builder.load(value, name="assignment_range_source")
            bounds = [
                self._prepare_destructuring_assignment_value(
                    self._builder.extract_value(source, index), source_type.element, target_type.element
                )
                for index in range(3)
            ]
            return self._emit_range_value(*bounds, self._builder.extract_value(source, 3))
        target_llvm = self._llvm_type(target_type)
        if (
            isinstance(value.type, ir.IntType)
            and isinstance(target_llvm, ir.IntType)
            and value.type.width > target_llvm.width
        ):
            value = self._builder.trunc(value, target_llvm)
        else:
            value = self._coerce_junction_argument(self._builder, value, source_type, target_type)
        return self._acquire_value(value, target_type)

    def _bind_destructuring(  # type: ignore[misc]
        self: CodeGenerator,
        pattern: ASTNode,
        value: ir.Value,
        semantic_type: SemanticType,
        slots: dict[str, ir.Value],
        *,
        transfer: bool = False,
        assignment: bool = False,
    ) -> ir.Value:
        """Bind selected leaves; on transfer, return the residual value for cleanup."""
        if pattern.type == ASTType.WILDCARD_PATTERN or pattern.value == "_":
            return value
        if pattern.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN}:
            name = str(pattern.value)
            if assignment:
                target_type = self._substitute_type(pattern.metadata["resolved_symbol"].type, self._type_substitutions)
                value = self._prepare_destructuring_assignment_value(value, semantic_type, target_type)
                self._builder.store(value, slots[name])
                return value
            if not transfer:
                value = self._acquire_value(value, semantic_type)
            if self._module_initializing:
                symbol = self._analysis["symbols"][name]
                slot = self.module.globals[symbol.codegen_name]
            else:
                slot = slots[name]
                self._locals[name] = slot
                self._local_semantic_types[name] = semantic_type
                self._track_managed_local(slot, semantic_type)
            self._builder.store(value, slot)
            return ir.Constant(value.type, None) if transfer else value
        if pattern.type == ASTType.TUPLE_PATTERN:
            if not isinstance(semantic_type, TupleType):
                raise self._error("Tuple destructuring requires a fixed tuple")
            if semantic_type.variadic and len(pattern.children) == 1:
                return self._bind_destructuring(pattern.children[0], value, semantic_type, slots, assignment=assignment)
            if semantic_type.variadic:
                self._bind_variadic_tuple(pattern, value, semantic_type, slots, assignment=assignment)
                return value
            for index, child in enumerate(pattern.children):
                if child.type == ASTType.REST_PATTERN:
                    if child.value == "_":
                        continue
                    tail_type = TupleType(semantic_type.elements[index:])
                    tail = ir.Constant(self._llvm_type(tail_type), None)
                    for offset in range(len(tail_type.elements)):
                        element = self._builder.extract_value(value, index + offset)
                        tail = self._builder.insert_value(tail, element, offset)
                    remaining = self._bind_destructuring(
                        child, tail, tail_type, slots, transfer=transfer, assignment=assignment
                    )
                    if transfer:
                        for offset in range(len(tail_type.elements)):
                            value = self._builder.insert_value(
                                value, self._builder.extract_value(remaining, offset), index + offset
                            )
                else:
                    remaining = self._bind_destructuring(
                        child,
                        self._builder.extract_value(value, index),
                        semantic_type.elements[index],
                        slots,
                        transfer=transfer,
                        assignment=assignment,
                    )
                    if transfer:
                        value = self._builder.insert_value(value, remaining, index)
            return value
        if pattern.type == ASTType.STRUCT_PATTERN:
            base_type = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
            if isinstance(base_type, ClassType):
                layout = (
                    self._specialized_class_name(base_type.name, semantic_type.arguments)
                    if isinstance(semantic_type, GenericType)
                    else base_type.name
                )
                for field in pattern.children:
                    name = str(field.value)
                    field_type = cast(SemanticType, self._class_field_types[layout][name])
                    pointer = self._object_field_pointer(value, layout, name)
                    self._bind_destructuring(
                        field.children[0], self._builder.load(pointer), field_type, slots, assignment=assignment
                    )
                return value
            layout = self._record_layout_name(semantic_type)
            for field in pattern.children:
                if field.type == ASTType.REST_PATTERN:
                    if field.value == "_":
                        continue
                    rest_type = self._substitute_type(self._analysis["node_types"][id(field)], self._type_substitutions)
                    rest_value = self._project_record_rest(field, value, semantic_type, rest_type)
                    remaining = self._bind_destructuring(
                        field, rest_value, rest_type, slots, transfer=transfer, assignment=assignment
                    )
                    if transfer:
                        rest_layout = self._record_layout_name(rest_type)
                        for name in field.metadata["record_rest_fields"]:
                            residual = self._builder.extract_value(remaining, self._record_fields[rest_layout][name])
                            value = self._builder.insert_value(value, residual, self._record_fields[layout][name])
                    continue
                name = str(field.value)
                field_type = cast(SemanticType, self._record_field_types[layout][name])
                field_value = self._record_field(value, layout, name)
                stored = self._stored_field_type(field_type)
                if transfer and isinstance(stored, RecordCellType):
                    # Other records can share the cell, so the pattern takes the parts of a copy.
                    cell = self._builder.extract_value(value, self._record_fields[layout][name])
                    field_value = self._acquire_value(field_value, field_type)
                    self._release_managed(cell, stored)
                remaining = self._bind_destructuring(
                    field.children[0], field_value, field_type, slots, transfer=transfer, assignment=assignment
                )
                if transfer:
                    value = self._with_record_field(value, layout, name, remaining)
        return value

    def _project_record_rest(self: CodeGenerator, pattern, value, source_type, target_type):  # type: ignore[misc]
        source_layout = self._record_layout_name(source_type)
        target_layout = self._record_layout_name(target_type)
        projected = ir.Constant(self._llvm_type(target_type), None)
        for name in pattern.metadata["record_rest_fields"]:
            field = self._builder.extract_value(value, self._record_fields[source_layout][name])
            projected = self._builder.insert_value(projected, field, self._record_fields[target_layout][name])
        return projected

    def _fixed_tuple_rest(self: CodeGenerator, value, semantic_type, index):  # type: ignore[misc]
        tail_type = TupleType(semantic_type.elements[index:])
        tail = ir.Constant(self._llvm_type(tail_type), None)
        for offset in range(len(tail_type.elements)):
            tail = self._builder.insert_value(tail, self._builder.extract_value(value, index + offset), offset)
        return tail, tail_type

    def _variadic_match_head(self: CodeGenerator, value, element_type):  # type: ignore[misc]
        pointer = ir.IntType(8).as_pointer()
        storage = self._entry_alloca(self._collection_element_llvm_type(element_type), "match_tuple_head")
        runtime = self.module.globals.get("sigil_tuple_get") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(8), (pointer, ir.IntType(64), pointer)), name="sigil_tuple_get"
        )
        status = self._builder.call(runtime, (value, ir.Constant(ir.IntType(64), 0), self._void_pointer(storage)))
        self._trap_on_runtime_failure(status, "match_tuple_head")
        head = self._builder.load(storage)
        return self._builder.trunc(head, ir.IntType(1)) if element_type == BOOL else head

    def _variadic_match_tail(self: CodeGenerator, value, semantic_type):  # type: ignore[misc]
        pointer = ir.IntType(8).as_pointer()
        runtime = self.module.globals.get("sigil_tuple_tail") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_tuple_tail"
        )
        tail = self._builder.call(runtime, (value,), name="match_tuple_tail")
        tail_type = OptionType(semantic_type)
        option = ir.Constant(self._llvm_type(tail_type), None)
        option = self._builder.insert_value(
            option, self._builder.icmp_unsigned("!=", tail, ir.Constant(pointer, None)), 0
        )
        return self._builder.insert_value(option, tail, 1), tail_type

    def _bind_variadic_tuple(self: CodeGenerator, pattern, value, semantic_type, slots, *, assignment):  # type: ignore[misc]
        head, rest = pattern.children
        element_type = semantic_type.elements[0]
        pointer = ir.IntType(8).as_pointer()
        if head.type != ASTType.WILDCARD_PATTERN:
            storage_type = self._collection_element_llvm_type(element_type)
            storage = self._entry_alloca(storage_type, "destructuring_head")
            runtime = self.module.globals.get("sigil_tuple_get") or ir.Function(
                self.module, ir.FunctionType(ir.IntType(8), (pointer, ir.IntType(64), pointer)), name="sigil_tuple_get"
            )
            status = self._builder.call(runtime, (value, ir.Constant(ir.IntType(64), 0), self._void_pointer(storage)))
            self._trap_on_runtime_failure(status, "destructuring_tuple_head")
            head_value = self._builder.load(storage)
            if element_type == BOOL:
                head_value = self._builder.trunc(head_value, ir.IntType(1))
            self._bind_destructuring(head, head_value, element_type, slots, assignment=assignment)
            if self._type_ops_contains_complex(element_type):
                self._release_typeops_value(head_value, element_type)
            else:
                self._release_managed(head_value, element_type)
        if rest.value != "_":
            runtime = self.module.globals.get("sigil_tuple_tail") or ir.Function(
                self.module, ir.FunctionType(pointer, (pointer,)), name="sigil_tuple_tail"
            )
            tail = self._builder.call(runtime, (value,), name="destructuring_tail")
            tail_type = OptionType(semantic_type)
            option = ir.Constant(self._llvm_type(tail_type), None)
            option = self._builder.insert_value(
                option, self._builder.icmp_unsigned("!=", tail, ir.Constant(pointer, None)), 0
            )
            option = self._builder.insert_value(option, tail, 1)
            self._bind_destructuring(rest, option, tail_type, slots, assignment=assignment)
            self._release_managed(option, tail_type)
