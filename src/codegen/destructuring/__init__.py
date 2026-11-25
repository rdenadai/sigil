"""Lower irrefutable destructuring bindings."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from llvmlite import ir

from src.analyzer.types import BOOL, COMPLEX, NONE, ClassType, GenericType, OptionType, SemanticType, TupleType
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
        if access.metadata.get("junction_scalar_receiver_distributed") or access.metadata.get("junction_member_plan"):
            slot = self._entry_alloca(payload.type, "safe_receiver")
            self._builder.store(payload, slot)
            name = str(access.value)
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
        left_node, right_node = node.children
        option_type = self._substitute_type(self._node_semantic_type(left_node), self._type_substitutions)
        option = self._emit_expression(left_node)
        present = self._builder.extract_value(option, 0)
        function = self._builder.function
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
        fallback = self._emit_expression(right_node, semantic_type)
        fallback = self._coerce_option_payload(
            fallback, semantic_type, node=right_node, source_type=self._node_semantic_type(right_node)
        )
        acquired_fallback = self._acquire_value(fallback, semantic_type)
        if right_node.metadata.get("owned_typeops_result"):
            self._release_expression_temporary(fallback, semantic_type)
        elif self._member_access_returns_call(right_node) or right_node.type not in {
            ASTType.IDENTIFIER,
            ASTType.CLASS_MEMBER_ACCESS,
            ASTType.ASSIGNMENT_EXPRESSION,
        }:
            if self._is_raw_typeops_literal(right_node):
                self._release_raw_typeops_argument(right_node, fallback, semantic_type)
            else:
                self._release_managed(fallback, semantic_type)
        for temporary, kind in reversed(getattr(self, "_expression_temporaries", [])[temporary_start:]):
            self._release_expression_temporary(temporary, kind)
        none_end = self._builder.block
        self._builder.branch(merge)
        self._builder.position_at_end(merge)
        result = self._builder.phi(self._result_payload_llvm_type(semantic_type), name="coalesce_value")
        result.add_incoming(payload, some_end)
        result.add_incoming(acquired_fallback, none_end)
        if left_node.metadata.get("owned_typeops_result"):
            self._release_expression_temporary(option, option_type)
        elif self._member_access_returns_call(left_node) or left_node.type not in {
            ASTType.IDENTIFIER,
            ASTType.CLASS_MEMBER_ACCESS,
            ASTType.ASSIGNMENT_EXPRESSION,
        }:
            self._release_managed(option, option_type)
        return self._mark_owned_typeops_result(node, result)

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
                    llvm_type = self._llvm_type(semantic_type)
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
                old = self._builder.load(target, name="destructuring_old_value")
                if self._type_ops_contains_complex(target_type):
                    self._release_typeops_value(old, target_type)
                else:
                    self._release_managed(old, target_type)
                self._builder.store(self._builder.load(slots[name]), target)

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
                if (
                    isinstance(target_type, TupleType)
                    and target_type.variadic
                    and isinstance(semantic_type, TupleType)
                    and not semantic_type.variadic
                ):
                    value = self._fixed_to_variadic_tuple(value, semantic_type, target_type)
                else:
                    value = self._coerce_junction_argument(self._builder, value, semantic_type, target_type)
                    value = self._acquire_value(value, target_type)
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
                    index = self._class_fields[layout][name] + 3
                    pointer = self._builder.gep(
                        value, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                    )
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
                index = self._record_fields[layout][name]
                field_value = self._builder.extract_value(value, index)
                remaining = self._bind_destructuring(
                    field.children[0], field_value, field_type, slots, transfer=transfer, assignment=assignment
                )
                if transfer:
                    value = self._builder.insert_value(value, remaining, index)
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
