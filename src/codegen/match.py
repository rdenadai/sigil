"""LLVM lowering for structural match expressions and statements."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    GenericType,
    INT8,
    INT32,
    INT64,
    RecordType,
    CollectionType,
    OptionType,
    ResultType,
    TupleType,
)
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType


class MatchCodegenMixin:
    def _emit_match_guard(self, arm, index, next_block, binding_snapshot, arm_temporaries):
        binding_tracking = self._save_managed_tracking()  # type: ignore[attr-defined]
        result_block = self._builder.function.append_basic_block(f"match_result_{index}")
        guard_block = self._builder.function.append_basic_block(f"match_guard_{index}")
        guard_false_block = self._builder.function.append_basic_block(f"match_guard_false_{index}")
        self._builder.branch(guard_block)
        self._builder.position_at_end(guard_block)
        previous_guard_snapshot = getattr(self, "_active_match_guard_snapshot", None)
        self._active_match_guard_snapshot = previous_guard_snapshot or binding_snapshot
        try:
            guard = self._emit_expression(arm.children[1])
        finally:
            self._active_match_guard_snapshot = previous_guard_snapshot
        for temporary, temporary_type in reversed(getattr(self, "_expression_temporaries", [])[len(arm_temporaries) :]):
            self._release_expression_temporary(temporary, temporary_type)  # type: ignore[attr-defined]
        self._builder.cbranch(guard, result_block, guard_false_block)
        self._builder.position_at_end(guard_false_block)
        self._release_tracked_since(binding_snapshot)
        self._discard_tracked_since(binding_snapshot)
        self._builder.branch(next_block)
        self._restore_managed_tracking(binding_tracking)  # type: ignore[attr-defined]
        self._builder.position_at_end(result_block)

    def _prepare_match_subject(self, node, subject_type):
        subject = self._emit_expression(node, subject_type)
        subject_owners = getattr(self, "_pending_tuple_owners", {}).pop(id(node), [])
        for _, owner, owner_type in subject_owners:
            self._track_expression_temporary(owner, owner_type)  # type: ignore[attr-defined]
        subject_owned = self._match_subject_is_owned(node)
        if not subject_owned and (
            self._managed_runtime(subject_type, "release") is not None  # type: ignore[attr-defined]
            or self._managed_value_needs_traversal(subject_type)  # type: ignore[attr-defined]
        ):
            subject = self._acquire_value(subject, subject_type)  # type: ignore[attr-defined]
            subject_owned = True
        tracked_subject = (
            subject_owned
            and not subject_owners
            and not node.metadata.get("owned_typeops_result")
            and not self._is_raw_typeops_literal(node)  # type: ignore[attr-defined]
            and (
                self._managed_runtime(subject_type, "release") is not None  # type: ignore[attr-defined]
                or self._managed_value_needs_traversal(subject_type)  # type: ignore[attr-defined]
            )
        )  # type: ignore[attr-defined]
        if tracked_subject:
            self._track_expression_temporary(subject, subject_type)  # type: ignore[attr-defined]
        return subject, subject_owners, subject_owned, tracked_subject

    def _release_match_subject(self, node, subject, subject_type, subject_slot, subject_owners, tracked_subject):
        if tracked_subject:
            self._forget_expression_temporary(subject)  # type: ignore[attr-defined]
        for _, owner, _ in subject_owners:
            self._forget_expression_temporary(owner)  # type: ignore[attr-defined]
        if node.metadata.get("owned_typeops_result"):
            self._release_expression_temporary(subject, subject_type)  # type: ignore[attr-defined]
        elif self._is_raw_typeops_literal(node):  # type: ignore[attr-defined]
            self._release_raw_typeops_argument(node, subject, subject_type)  # type: ignore[attr-defined]
        else:
            self._release_expression_temporary(  # type: ignore[attr-defined]
                self._builder.load(subject_slot, name="match_subject_to_release"), subject_type
            )

    def _emit_match_expression(self, node: ASTNode, expected_type=None) -> ir.Value:
        subject_type = self._substitute_type(self._analysis["node_types"][id(node.value)], self._type_substitutions)  # type: ignore[attr-defined]
        result_semantic_type = self._substitute_type(  # type: ignore[attr-defined]
            expected_type or self._analysis["node_types"][id(node)],
            self._type_substitutions,  # type: ignore[attr-defined]
        )
        subject, subject_owners, subject_owned, tracked_subject = self._prepare_match_subject(node.value, subject_type)
        subject_slot = self._builder.alloca(subject.type, name="match_subject")
        self._builder.store(subject, subject_slot)
        merge_block = self._builder.function.append_basic_block("match_merge")
        incoming: list[tuple[ir.Value, ir.Block]] = []

        for index, arm in enumerate(node.children):
            arm_temporaries = list(getattr(self, "_expression_temporaries", []))
            pattern = arm.children[0]
            result_node = arm.children[-1]
            next_block = self._builder.function.append_basic_block(f"match_next_{index}")
            arm_block = self._builder.function.append_basic_block(f"match_arm_{index}")
            subject_value = self._builder.load(subject_slot, name="match_subject_value")
            condition = self._emit_match_pattern(pattern, subject_value, subject_type)
            self._builder.cbranch(condition, arm_block, next_block)
            self._builder.position_at_end(arm_block)

            saved_scope = self._save_local_scope()
            binding_snapshot = self._cleanup_snapshot()
            self._emit_match_bindings(pattern, subject_value, subject_type)
            if len(arm.children) == 3:
                self._emit_match_guard(arm, index, next_block, binding_snapshot, arm_temporaries)
            previous_guard_snapshot = getattr(self, "_active_match_guard_snapshot", None)
            self._active_match_guard_snapshot = previous_guard_snapshot or binding_snapshot
            try:
                result = self._emit_expression(result_node, expected_type)
            finally:
                self._active_match_guard_snapshot = previous_guard_snapshot
            original = result
            original_type = self._substitute_type(  # type: ignore[attr-defined]
                self._analysis["node_types"].get(id(result_node)),  # type: ignore[attr-defined]
                self._type_substitutions,  # type: ignore[attr-defined]
            )
            if (
                expected_type is not None
                and result.type == self._llvm_type(expected_type)  # type: ignore[attr-defined]
                and result.type != self._llvm_type(original_type)  # type: ignore[attr-defined]
            ):
                original_type = expected_type
            if expected_type is not None:
                result = self._coerce_ternary_value(result, result_node, expected_type)
            if self._type_ops_contains_complex(result_semantic_type):  # type: ignore[attr-defined]
                if result_node.metadata.get("owned_typeops_result") and original_type == result_semantic_type:
                    self._forget_expression_temporary(original)  # type: ignore[attr-defined]
                else:
                    result = self._acquire_value(result, result_semantic_type)  # type: ignore[attr-defined]
                    if result_node.metadata.get("owned_typeops_result"):
                        self._release_expression_temporary(original, original_type)  # type: ignore[attr-defined]
                    elif self._is_raw_typeops_literal(result_node):  # type: ignore[attr-defined]
                        self._release_raw_typeops_argument(result_node, original, original_type)  # type: ignore[attr-defined]
            elif result_node.metadata.get("owned_typeops_result"):
                self._forget_expression_temporary(original)  # type: ignore[attr-defined]
            elif self._match_result_is_borrowed(result_node):
                self._retain_managed(result, result_semantic_type)
            for temporary, temporary_type in reversed(
                getattr(self, "_expression_temporaries", [])[len(arm_temporaries) :]
            ):
                self._release_expression_temporary(temporary, temporary_type)  # type: ignore[attr-defined]
            setattr(self, "_expression_temporaries", arm_temporaries)
            self._release_tracked_since(binding_snapshot)
            self._discard_tracked_since(binding_snapshot)
            result_end = self._builder.block
            self._builder.branch(merge_block)
            incoming.append((result, result_end))
            self._restore_local_scope(saved_scope)
            self._builder.position_at_end(next_block)

        self._builder.unreachable()
        self._builder.position_at_end(merge_block)
        result_type = self._llvm_type(result_semantic_type)  # type: ignore[attr-defined]
        phi = self._builder.phi(result_type, name="match_result")
        for value, block in incoming:
            phi.add_incoming(value, block)
        if (
            self._type_ops_contains_complex(result_semantic_type)  # type: ignore[attr-defined]
            or self._managed_runtime(result_semantic_type, "release") is not None  # type: ignore[attr-defined]
            or self._managed_value_needs_traversal(result_semantic_type)  # type: ignore[attr-defined]
        ):
            node.metadata["owned_typeops_result"] = True
            self._track_expression_temporary(phi, result_semantic_type)  # type: ignore[attr-defined]
        else:
            node.metadata.pop("owned_typeops_result", None)
        if subject_owned:
            self._release_match_subject(
                node.value, subject, subject_type, subject_slot, subject_owners, tracked_subject
            )
        return phi

    def _emit_match_statement(self, node: ASTNode, function_name: str, is_main: bool = False) -> bool:
        subject_type = self._substitute_type(self._analysis["node_types"][id(node.value)], self._type_substitutions)  # type: ignore[attr-defined]
        subject, subject_owners, subject_owned, tracked_subject = self._prepare_match_subject(node.value, subject_type)
        subject_slot = self._builder.alloca(subject.type, name="match_subject")
        self._builder.store(subject, subject_slot)
        merge_block = self._builder.function.append_basic_block("match_merge")

        for index, arm in enumerate(node.children):
            arm_temporaries = list(getattr(self, "_expression_temporaries", []))
            pattern = arm.children[0]
            next_block = self._builder.function.append_basic_block(f"match_next_{index}")
            arm_block = self._builder.function.append_basic_block(f"match_arm_{index}")
            subject_value = self._builder.load(subject_slot, name="match_subject_value")
            condition = self._emit_match_pattern(pattern, subject_value, subject_type)
            self._builder.cbranch(condition, arm_block, next_block)
            self._builder.position_at_end(arm_block)
            saved_scope = self._save_local_scope()
            binding_snapshot = self._cleanup_snapshot()
            self._emit_match_bindings(pattern, subject_value, subject_type)
            if len(arm.children) == 3:
                self._emit_match_guard(arm, index, next_block, binding_snapshot, arm_temporaries)
            previous_guard_snapshot = getattr(self, "_active_match_guard_snapshot", None)
            self._active_match_guard_snapshot = previous_guard_snapshot or binding_snapshot
            try:
                if arm.children[-1].type == ASTType.ASSIGNMENT_EXPRESSION:
                    value = self._emit_assignment(arm.children[-1], discard=True)  # type: ignore[attr-defined]
                else:
                    value = self._emit_expression(arm.children[-1])
            finally:
                self._active_match_guard_snapshot = previous_guard_snapshot
            if arm.children[-1].metadata.get("owned_typeops_result"):
                self._release_expression_temporary(value, self._analysis["node_types"].get(id(arm.children[-1])))  # type: ignore[attr-defined]
            elif self._is_raw_typeops_literal(arm.children[-1]):  # type: ignore[attr-defined]
                self._release_raw_typeops_argument(  # type: ignore[attr-defined]
                    arm.children[-1],
                    value,
                    self._analysis["node_types"].get(id(arm.children[-1])),  # type: ignore[attr-defined]
                )
                getattr(self, "_pending_tuple_owners", {}).pop(id(arm.children[-1]), None)
            elif not self._match_result_is_borrowed(arm.children[-1]):
                self._release_managed(value, self._analysis["node_types"].get(id(arm.children[-1])))
            for temporary, temporary_type in reversed(
                getattr(self, "_expression_temporaries", [])[len(arm_temporaries) :]
            ):
                self._release_expression_temporary(temporary, temporary_type)  # type: ignore[attr-defined]
            setattr(self, "_expression_temporaries", arm_temporaries)
            self._release_tracked_since(binding_snapshot)
            self._discard_tracked_since(binding_snapshot)
            if not self._builder.block.is_terminated:
                self._builder.branch(merge_block)
            self._restore_local_scope(saved_scope)
            self._builder.position_at_end(next_block)

        self._builder.unreachable()
        self._builder.position_at_end(merge_block)
        if subject_owned:
            self._release_match_subject(
                node.value, subject, subject_type, subject_slot, subject_owners, tracked_subject
            )
        return False

    def _match_subject_is_owned(self, node: ASTNode) -> bool:
        if node.type == ASTType.CLASS_MEMBER_ACCESS:
            return bool(node.children and node.children[0].type == ASTType.CALL_EXPRESSION)
        return node.type not in {ASTType.IDENTIFIER, ASTType.ASSIGNMENT_EXPRESSION}

    def _match_result_is_borrowed(self, node: ASTNode) -> bool:
        if node.type in {ASTType.IDENTIFIER, ASTType.ASSIGNMENT_EXPRESSION}:
            return True
        return node.type == ASTType.CLASS_MEMBER_ACCESS and not (
            node.children and node.children[0].type == ASTType.CALL_EXPRESSION
        )

    def _list_pattern_element(self, value, index: int, element_type):
        pointer = ir.IntType(8).as_pointer()
        storage = self._entry_alloca(self._collection_element_llvm_type(element_type), "match_list_element")  # type: ignore[attr-defined]
        runtime = self.module.globals.get("sigil_list_get") or ir.Function(  # type: ignore[attr-defined]
            self.module,  # type: ignore[attr-defined]
            ir.FunctionType(ir.IntType(8), (pointer, ir.IntType(64), pointer)),
            name="sigil_list_get",
        )
        status = self._builder.call(runtime, (value, ir.Constant(ir.IntType(64), index), self._void_pointer(storage)))  # type: ignore[attr-defined]
        self._trap_on_runtime_failure(status, "match_list_element")  # type: ignore[attr-defined]
        element = self._builder.load(storage)
        return self._builder.trunc(element, ir.IntType(1)) if element_type == BOOL else element

    def _release_list_pattern_element(self, value, element_type):
        if self._type_ops_contains_complex(element_type):  # type: ignore[attr-defined]
            self._release_typeops_value(value, element_type)  # type: ignore[attr-defined]
        else:
            self._release_managed(value, element_type)

    def _emit_list_match_pattern(self, pattern, value, semantic_type):
        if not isinstance(semantic_type, CollectionType) or not semantic_type.name.startswith("list["):
            raise self._error("List pattern requires a list subject")
        pointer = ir.IntType(8).as_pointer()
        runtime = self.module.globals.get("sigil_list_len") or ir.Function(  # type: ignore[attr-defined]
            self.module,  # type: ignore[attr-defined]
            ir.FunctionType(ir.IntType(64), (pointer,)),
            name="sigil_list_len",
        )
        has_rest = bool(pattern.children and pattern.children[-1].type == ASTType.REST_PATTERN)
        prefix = len(pattern.children) - int(has_rest)
        length = self._builder.call(runtime, (value,), name="match_list_length")
        enough = self._builder.icmp_unsigned(">=" if has_rest else "==", length, ir.Constant(ir.IntType(64), prefix))
        tested = [
            (index, child)
            for index, child in enumerate(pattern.children[:prefix])
            if child.type not in {ASTType.IDENTIFIER_PATTERN, ASTType.WILDCARD_PATTERN}
        ]
        if not tested:
            return enough
        match_block = self._builder.function.append_basic_block("match_list_check")
        short_block = self._builder.function.append_basic_block("match_list_short")
        merge_block = self._builder.function.append_basic_block("match_list_checked")
        self._builder.cbranch(enough, match_block, short_block)
        self._builder.position_at_end(match_block)
        result = ir.Constant(ir.IntType(1), 1)
        for index, child in tested:
            element = self._list_pattern_element(value, index, semantic_type.element)
            matched = self._emit_match_pattern(child, element, semantic_type.element)
            self._release_list_pattern_element(element, semantic_type.element)
            result = self._builder.and_(result, matched)
        matched_block = self._builder.block
        self._builder.branch(merge_block)
        self._builder.position_at_end(short_block)
        self._builder.branch(merge_block)
        self._builder.position_at_end(merge_block)
        phi = self._builder.phi(ir.IntType(1), name="match_list_result")
        phi.add_incoming(result, matched_block)
        phi.add_incoming(ir.Constant(ir.IntType(1), 0), short_block)
        return phi

    def _emit_list_match_bindings(self, pattern, value, semantic_type):
        for index, child in enumerate(pattern.children):
            if child.type == ASTType.REST_PATTERN:
                if child.value == "_":
                    continue
                tail = self._list_pattern_tail(value, index)
                self._define_match_binding(str(child.value), tail, semantic_type)
                self._release_managed(tail, semantic_type)
            elif self._pattern_binding_names(child):
                element = self._list_pattern_element(value, index, semantic_type.element)
                self._emit_match_bindings(child, element, semantic_type.element)
                self._release_list_pattern_element(element, semantic_type.element)

    def _list_pattern_tail(self, value, index: int):
        pointer = ir.IntType(8).as_pointer()
        runtime = self.module.globals.get("sigil_list_tail") or ir.Function(  # type: ignore[attr-defined]
            self.module,  # type: ignore[attr-defined]
            ir.FunctionType(pointer, (pointer, ir.IntType(64))),
            name="sigil_list_tail",
        )
        return self._builder.call(runtime, (value, ir.Constant(ir.IntType(64), index)), name="match_list_tail")

    def _owned_match_binding(self, pattern, name, value, semantic_type):
        if pattern.type == ASTType.OR_PATTERN:
            return self._owned_or_binding(pattern, name, value, semantic_type)
        if pattern.type == ASTType.IDENTIFIER_PATTERN and str(pattern.value) == name:
            return self._acquire_value(value, semantic_type)  # type: ignore[attr-defined]
        if pattern.type == ASTType.BINDING_PATTERN:
            if str(pattern.value) == name:
                return self._acquire_value(value, semantic_type)  # type: ignore[attr-defined]
            return self._owned_match_binding(pattern.children[0], name, value, semantic_type)
        if pattern.type == ASTType.RESULT_PATTERN:
            index = 1 if pattern.value == "Ok" else 2
            kind = semantic_type.success if index == 1 else semantic_type.error
            return self._owned_match_binding(pattern.children[0], name, self._builder.extract_value(value, index), kind)
        if pattern.type == ASTType.LIST_PATTERN:
            for index, child in enumerate(pattern.children):
                if name not in self._pattern_binding_names(child):
                    continue
                if child.type == ASTType.REST_PATTERN:
                    return self._list_pattern_tail(value, index)
                element = self._list_pattern_element(value, index, semantic_type.element)
                result = self._owned_match_binding(child, name, element, semantic_type.element)
                self._release_list_pattern_element(element, semantic_type.element)
                return result
        if pattern.type == ASTType.TUPLE_PATTERN:
            if semantic_type.variadic:
                head, rest = pattern.children
                if str(rest.value) == name:
                    return self._variadic_match_tail(value, semantic_type)[0]  # type: ignore[attr-defined]
                element = self._variadic_match_head(value, semantic_type.elements[0])  # type: ignore[attr-defined]
                result = self._owned_match_binding(head, name, element, semantic_type.elements[0])
                self._release_list_pattern_element(element, semantic_type.elements[0])
                return result
            for index, child in enumerate(pattern.children):
                if name in self._pattern_binding_names(child):
                    if child.type == ASTType.REST_PATTERN:
                        tail, tail_type = self._fixed_tuple_rest(value, semantic_type, index)  # type: ignore[attr-defined]
                        return self._acquire_value(tail, tail_type)  # type: ignore[attr-defined]
                    return self._owned_match_binding(
                        child, name, self._builder.extract_value(value, index), semantic_type.elements[index]
                    )
        if pattern.type == ASTType.STRUCT_PATTERN:
            base = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
            if isinstance(base, RecordType):
                layout = self._record_layout_name(semantic_type)  # type: ignore[attr-defined]
                for field in pattern.children:
                    if field.type == ASTType.REST_PATTERN:
                        if str(field.value) == name:
                            kind = self._substitute_type(
                                self._analysis["node_types"][id(field)], self._type_substitutions
                            )  # type: ignore[attr-defined]
                            projected = self._project_record_rest(field, value, semantic_type, kind)  # type: ignore[attr-defined]
                            return self._acquire_value(projected, kind)  # type: ignore[attr-defined]
                        continue
                    if name in self._pattern_binding_names(field.children[0]):
                        field_name = str(field.value)
                        field_type = self._record_field_types[layout][field_name]
                        field_value = self._builder.extract_value(value, self._record_fields[layout][field_name])
                        return self._owned_match_binding(field.children[0], name, field_value, field_type)
                raise self._error(f"Cannot determine match binding value for '{name}'")
            layout = semantic_type.name
            for field in pattern.children:
                if name not in self._pattern_binding_names(field.children[0]):
                    continue
                field_name = str(field.value)
                field_type = self._class_field_types[layout][field_name]
                index = self._class_fields[layout][field_name] + 3
                pointer = self._builder.gep(value, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)])
                return self._owned_match_binding(field.children[0], name, self._builder.load(pointer), field_type)
        raise self._error(f"Cannot determine match binding value for '{name}'")

    def _owned_or_binding(self, pattern, name, value, semantic_type):
        merge = self._builder.function.append_basic_block("match_or_binding_merge")
        incoming = []
        for alternative in pattern.children:
            matched = self._emit_match_pattern(alternative, value, semantic_type)
            selected = self._builder.function.append_basic_block("match_or_binding_selected")
            next_block = self._builder.function.append_basic_block("match_or_binding_next")
            self._builder.cbranch(matched, selected, next_block)
            self._builder.position_at_end(selected)
            result = self._owned_match_binding(alternative, name, value, semantic_type)
            selected_end = self._builder.block
            self._builder.branch(merge)
            incoming.append((result, selected_end))
            self._builder.position_at_end(next_block)
        self._builder.unreachable()
        self._builder.position_at_end(merge)
        result = self._builder.phi(self._llvm_type(self._match_binding_type(pattern, name, semantic_type)))
        for item, block in incoming:
            result.add_incoming(item, block)
        return result

    @staticmethod
    def _contains_list_pattern(pattern):
        return (
            pattern.type == ASTType.LIST_PATTERN
            or (
                pattern.type == ASTType.TUPLE_PATTERN
                and any(child.type == ASTType.REST_PATTERN for child in pattern.children)
            )
            or any(MatchCodegenMixin._contains_list_pattern(child) for child in pattern.children)
        )

    @staticmethod
    def _contains_branching_pattern(pattern):
        return pattern.type in {ASTType.OR_PATTERN, ASTType.RESULT_PATTERN} or any(
            MatchCodegenMixin._contains_branching_pattern(child) for child in pattern.children
        )

    def _emit_match_pattern(self, pattern: ASTNode, value: ir.Value, semantic_type) -> ir.Value:
        if pattern.type == ASTType.RESULT_PATTERN:
            if not isinstance(semantic_type, ResultType):
                raise self._error("Result pattern requires a Result value")
            expected_tag = 1 if pattern.value == "Ok" else 0
            tag = self._builder.extract_value(value, 0, name="match_result_tag")
            tag_match = self._builder.icmp_unsigned(
                "==", tag, ir.Constant(ir.IntType(8), expected_tag), name="match_result_tag_match"
            )
            matching = self._builder.function.append_basic_block("match_result_payload")
            merge = self._builder.function.append_basic_block("match_result_merge")
            mismatch_block = self._builder.block
            self._builder.cbranch(tag_match, matching, merge)
            self._builder.position_at_end(matching)
            payload_index = 1 if pattern.value == "Ok" else 2
            payload = self._builder.extract_value(value, payload_index, name="match_result_payload")
            payload_match = self._emit_match_pattern(
                pattern.children[0], payload, semantic_type.success if pattern.value == "Ok" else semantic_type.error
            )
            payload_block = self._builder.block
            self._builder.branch(merge)
            self._builder.position_at_end(merge)
            result = self._builder.phi(ir.IntType(1), name="match_result_pattern")
            result.add_incoming(ir.Constant(ir.IntType(1), 0), mismatch_block)
            result.add_incoming(payload_match, payload_block)
            return result
        if pattern.type in {ASTType.WILDCARD_PATTERN, ASTType.IDENTIFIER_PATTERN}:
            return ir.Constant(ir.IntType(1), 1)
        if pattern.type == ASTType.BINDING_PATTERN:
            return self._emit_match_pattern(pattern.children[0], value, semantic_type)
        if pattern.type == ASTType.OR_PATTERN:
            result = ir.Constant(ir.IntType(1), 0)
            for alternative in pattern.children:
                result = self._builder.or_(result, self._emit_match_pattern(alternative, value, semantic_type))
            return result
        if pattern.type == ASTType.LIST_PATTERN:
            return self._emit_list_match_pattern(pattern, value, semantic_type)
        if pattern.type == ASTType.TUPLE_PATTERN:
            if not isinstance(semantic_type, TupleType):
                raise self._error("Tuple match pattern requires a tuple value")
            if semantic_type.variadic:
                element = self._variadic_match_head(value, semantic_type.elements[0])  # type: ignore[attr-defined]
                result = self._emit_match_pattern(pattern.children[0], element, semantic_type.elements[0])
                self._release_list_pattern_element(element, semantic_type.elements[0])
                return result
            result = ir.Constant(ir.IntType(1), 1)
            for index, child in enumerate(pattern.children):
                if child.type == ASTType.REST_PATTERN:
                    break
                child_value = self._builder.extract_value(value, index, name="match_tuple_element")
                result = self._builder.and_(
                    result,
                    self._emit_match_pattern(child, child_value, semantic_type.elements[index]),
                )
            return result
        if pattern.type == ASTType.RANGE_PATTERN:
            left, right = pattern.children
            left_value = self._emit_expression(left, semantic_type)
            right_value = self._emit_expression(right, semantic_type)
            lower_operator = ">="
            upper_operator = "<=" if pattern.value == TokenOperator.RANGE_INCLUSIVE else "<"
            lower = self._builder.icmp_signed(lower_operator, value, left_value, name="match_range_lower")
            upper = self._builder.icmp_signed(upper_operator, value, right_value, name="match_range_upper")
            return self._builder.and_(lower, upper, name="match_range")
        if pattern.type == ASTType.STRUCT_PATTERN:
            result = ir.Constant(ir.IntType(1), 1)
            base = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
            if isinstance(base, RecordType):
                layout_name = self._record_layout_name(semantic_type)  # type: ignore[attr-defined]
                for field in pattern.children:
                    if field.type == ASTType.REST_PATTERN:
                        continue
                    name = str(field.value)
                    field_type = self._record_field_types[layout_name][name]
                    field_value = self._builder.extract_value(value, self._record_fields[layout_name][name])
                    result = self._builder.and_(
                        result, self._emit_match_pattern(field.children[0], field_value, field_type)
                    )
                return result
            layout_name = semantic_type.name
            for field in pattern.children:
                field_type = self._class_field_types[layout_name][str(field.value)]
                field_index = self._class_fields[layout_name][str(field.value)] + 3
                field_pointer = self._builder.gep(
                    value,
                    [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index)],
                    inbounds=True,
                    name="match_field_pointer",
                )
                field_value = self._builder.load(field_pointer, name="match_field_value")
                result = self._builder.and_(
                    result,
                    self._emit_match_pattern(field.children[0], field_value, field_type),
                )
            return result
        literal = self._emit_expression(pattern, semantic_type)
        if semantic_type in {INT8, INT32, INT64, BOOL}:
            return self._builder.icmp_signed("==", value, literal, name="match_literal")
        if semantic_type in {FLOAT32, FLOAT64}:
            return self._builder.fcmp_ordered("==", value, literal, name="match_literal")
        if semantic_type == COMPLEX:
            value = self._builder.load(value, name="match_complex_value")
            literal = self._builder.load(literal, name="match_complex_literal")
            real_equal = self._builder.fcmp_ordered(
                "==",
                self._builder.extract_value(value, 0, name="match_complex_real"),
                self._builder.extract_value(literal, 0, name="match_literal_real"),
                name="match_complex_real_equal",
            )
            imaginary_equal = self._builder.fcmp_ordered(
                "==",
                self._builder.extract_value(value, 1, name="match_complex_imaginary"),
                self._builder.extract_value(literal, 1, name="match_literal_imaginary"),
                name="match_complex_imaginary_equal",
            )
            return self._builder.and_(real_equal, imaginary_equal, name="match_complex_equal")
        matched = self._emit_typeops_equality(value, literal, semantic_type)
        if not self._match_result_is_borrowed(pattern):
            self._release_managed(literal, semantic_type)
        return matched

    def _emit_match_bindings(self, pattern: ASTNode, value: ir.Value, semantic_type) -> None:
        if pattern.type == ASTType.RESULT_PATTERN:
            payload_index = 1 if pattern.value == "Ok" else 2
            payload_type = semantic_type.success if pattern.value == "Ok" else semantic_type.error
            payload = self._builder.extract_value(value, payload_index, name="match_result_binding_payload")
            self._emit_match_bindings(pattern.children[0], payload, payload_type)
            return
        if pattern.type in {ASTType.IDENTIFIER_PATTERN, ASTType.IDENTIFIER}:
            self._define_match_binding(str(pattern.value), value, semantic_type)
            return
        if pattern.type == ASTType.BINDING_PATTERN:
            self._emit_match_bindings(pattern.children[0], value, semantic_type)
            self._define_match_binding(str(pattern.value), value, semantic_type)
            return
        if pattern.type == ASTType.OR_PATTERN:
            if self._contains_list_pattern(pattern) or any(
                self._contains_branching_pattern(alternative) for alternative in pattern.children
            ):
                names = tuple(self._pattern_binding_names(pattern))
                types = {name: self._match_binding_type(pattern, name, semantic_type) for name in names}
                merge = self._builder.function.append_basic_block("match_or_bindings_merge")
                incoming = []
                for alternative in pattern.children:
                    matched = self._emit_match_pattern(alternative, value, semantic_type)
                    selected = self._builder.function.append_basic_block("match_or_bindings_selected")
                    next_block = self._builder.function.append_basic_block("match_or_bindings_next")
                    self._builder.cbranch(matched, selected, next_block)
                    self._builder.position_at_end(selected)
                    values = {
                        name: self._owned_match_binding(alternative, name, value, semantic_type) for name in names
                    }
                    selected_end = self._builder.block
                    self._builder.branch(merge)
                    incoming.append((values, selected_end))
                    self._builder.position_at_end(next_block)
                self._builder.unreachable()
                self._builder.position_at_end(merge)
                bindings = {}
                for name in names:
                    selected = self._builder.phi(self._llvm_type(types[name]))
                    for values, block in incoming:
                        selected.add_incoming(values[name], block)
                    bindings[name] = selected
                for name, selected in bindings.items():
                    self._define_match_binding(name, selected, types[name])
                    self._release_list_pattern_element(selected, types[name])
                return
            for name in self._pattern_binding_names(pattern):
                selected = None
                for alternative in reversed(pattern.children):
                    alternative_condition = self._emit_match_pattern(alternative, value, semantic_type)
                    alternative_value = self._match_binding_value(alternative, name, value, semantic_type)
                    selected = (
                        alternative_value
                        if selected is None
                        else self._builder.select(
                            alternative_condition,
                            alternative_value,
                            selected,
                            name="match_or_binding",
                        )
                    )
                self._define_match_binding(
                    name,
                    selected,
                    self._match_binding_type(pattern, name, semantic_type),
                )
            return
        if pattern.type == ASTType.LIST_PATTERN:
            self._emit_list_match_bindings(pattern, value, semantic_type)
            return
        if pattern.type == ASTType.TUPLE_PATTERN:
            if semantic_type.variadic:
                head, rest = pattern.children
                if self._pattern_binding_names(head):
                    element = self._variadic_match_head(value, semantic_type.elements[0])  # type: ignore[attr-defined]
                    self._emit_match_bindings(head, element, semantic_type.elements[0])
                    self._release_list_pattern_element(element, semantic_type.elements[0])
                if rest.value != "_":
                    tail, tail_type = self._variadic_match_tail(value, semantic_type)  # type: ignore[attr-defined]
                    self._define_match_binding(str(rest.value), tail, tail_type)
                    self._release_managed(tail, tail_type)
                return
            for index, child in enumerate(pattern.children):
                if child.type == ASTType.REST_PATTERN:
                    if child.value != "_":
                        tail, tail_type = self._fixed_tuple_rest(value, semantic_type, index)  # type: ignore[attr-defined]
                        self._define_match_binding(str(child.value), tail, tail_type)
                    continue
                child_value = self._builder.extract_value(value, index, name="match_tuple_binding")
                self._emit_match_bindings(child, child_value, semantic_type.elements[index])
            return
        if pattern.type != ASTType.STRUCT_PATTERN:
            return
        base = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
        if isinstance(base, RecordType):
            layout_name = self._record_layout_name(semantic_type)  # type: ignore[attr-defined]
            for field in pattern.children:
                if field.type == ASTType.REST_PATTERN:
                    if field.value != "_":
                        rest_type = self._substitute_type(
                            self._analysis["node_types"][id(field)], self._type_substitutions
                        )  # type: ignore[attr-defined]
                        projected = self._project_record_rest(field, value, semantic_type, rest_type)  # type: ignore[attr-defined]
                        self._define_match_binding(str(field.value), projected, rest_type)
                    continue
                name = str(field.value)
                field_type = self._record_field_types[layout_name][name]
                field_value = self._builder.extract_value(value, self._record_fields[layout_name][name])
                self._emit_match_bindings(field.children[0], field_value, field_type)
            return
        layout_name = semantic_type.name
        for field in pattern.children:
            field_name = str(field.value)
            field_type = self._class_field_types[layout_name][field_name]
            field_index = self._class_fields[layout_name][field_name] + 3
            field_pointer = self._builder.gep(
                value,
                [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index)],
                inbounds=True,
                name="match_binding_field_pointer",
            )
            field_value = self._builder.load(field_pointer, name="match_binding_field")
            self._emit_match_bindings(field.children[0], field_value, field_type)

    def _define_match_binding(self, name: str, value: ir.Value, semantic_type) -> None:
        if self._type_ops_contains_complex(semantic_type):  # type: ignore[attr-defined]
            value = self._acquire_value(value, semantic_type)  # type: ignore[attr-defined]
        else:
            self._retain_managed(value, semantic_type)
        slot = self._builder.alloca(value.type, name=name)
        self._builder.store(value, slot)
        self._locals[name] = slot
        self._local_semantic_types[name] = semantic_type
        self._track_managed_local(slot, semantic_type)

    def _pattern_binding_names(self, pattern: ASTNode) -> tuple[str, ...]:
        names: list[str] = []
        if pattern.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN} and pattern.value != "_":
            names.append(str(pattern.value))
        elif pattern.type == ASTType.BINDING_PATTERN:
            names.extend(self._pattern_binding_names(pattern.children[0]))
            names.append(str(pattern.value))
        else:
            for child in pattern.children:
                if child.type == ASTType.MAP_ENTRY and child.children:
                    names.extend(self._pattern_binding_names(child.children[0]))
                elif child.type != ASTType.MAP_ENTRY:
                    names.extend(self._pattern_binding_names(child))
        return tuple(dict.fromkeys(names))

    def _match_binding_value(self, pattern: ASTNode, name: str, value: ir.Value, semantic_type):
        if pattern.type == ASTType.IDENTIFIER_PATTERN and str(pattern.value) == name:
            return value
        if pattern.type == ASTType.BINDING_PATTERN:
            if str(pattern.value) == name:
                return value
            return self._match_binding_value(pattern.children[0], name, value, semantic_type)
        if pattern.type == ASTType.TUPLE_PATTERN and isinstance(semantic_type, TupleType):
            for index, child in enumerate(pattern.children):
                if child.type == ASTType.REST_PATTERN:
                    if str(child.value) == name:
                        return self._fixed_tuple_rest(value, semantic_type, index)[0]  # type: ignore[attr-defined]
                    continue
                child_value = self._builder.extract_value(value, index, name="match_binding_element")
                result = self._match_binding_value(child, name, child_value, semantic_type.elements[index])
                if result is not None:
                    return result
        if pattern.type == ASTType.STRUCT_PATTERN:
            base = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
            if isinstance(base, RecordType):
                layout = self._record_layout_name(semantic_type)  # type: ignore[attr-defined]
                for field in pattern.children:
                    if field.type == ASTType.REST_PATTERN:
                        if str(field.value) == name:
                            kind = self._substitute_type(
                                self._analysis["node_types"][id(field)], self._type_substitutions
                            )  # type: ignore[attr-defined]
                            return self._project_record_rest(field, value, semantic_type, kind)  # type: ignore[attr-defined]
                        continue
                    field_name = str(field.value)
                    field_type = self._record_field_types[layout][field_name]
                    field_value = self._builder.extract_value(value, self._record_fields[layout][field_name])
                    result = self._match_binding_value(field.children[0], name, field_value, field_type)
                    if result is not None:
                        return result
                return None
            layout_name = semantic_type.name
            for field in pattern.children:
                field_name = str(field.value)
                field_type = self._class_field_types[layout_name][field_name]
                field_index = self._class_fields[layout_name][field_name] + 3
                field_pointer = self._builder.gep(
                    value,
                    [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index)],
                    inbounds=True,
                    name="match_binding_field_pointer",
                )
                field_value = self._builder.load(field_pointer, name="match_binding_field")
                result = self._match_binding_value(field.children[0], name, field_value, field_type)
                if result is not None:
                    return result
        return None

    def _match_binding_type(self, pattern: ASTNode, name: str, semantic_type):
        if pattern.type == ASTType.IDENTIFIER_PATTERN and str(pattern.value) == name:
            return semantic_type
        if pattern.type == ASTType.BINDING_PATTERN:
            if str(pattern.value) == name:
                return semantic_type
            return self._match_binding_type(pattern.children[0], name, semantic_type)
        if pattern.type == ASTType.OR_PATTERN:
            return self._match_binding_type(pattern.children[0], name, semantic_type)
        if pattern.type == ASTType.RESULT_PATTERN and isinstance(semantic_type, ResultType):
            kind = semantic_type.success if pattern.value == "Ok" else semantic_type.error
            return self._match_binding_type(pattern.children[0], name, kind)
        if pattern.type == ASTType.LIST_PATTERN and isinstance(semantic_type, CollectionType):
            for child in pattern.children:
                if name in self._pattern_binding_names(child):
                    if child.type == ASTType.REST_PATTERN:
                        return semantic_type
                    return self._match_binding_type(child, name, semantic_type.element)
        if pattern.type == ASTType.TUPLE_PATTERN and isinstance(semantic_type, TupleType):
            for index, child in enumerate(pattern.children):
                if name in self._pattern_binding_names(child):
                    if child.type == ASTType.REST_PATTERN:
                        return (
                            OptionType(semantic_type)
                            if semantic_type.variadic
                            else TupleType(semantic_type.elements[index:])
                        )
                    return self._match_binding_type(child, name, semantic_type.elements[index])
        if pattern.type == ASTType.STRUCT_PATTERN:
            base = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
            if isinstance(base, RecordType):
                layout = self._record_layout_name(semantic_type)  # type: ignore[attr-defined]
                for field in pattern.children:
                    if field.type == ASTType.REST_PATTERN:
                        if str(field.value) == name:
                            return self._substitute_type(
                                self._analysis["node_types"][id(field)], self._type_substitutions
                            )  # type: ignore[attr-defined]
                    elif name in self._pattern_binding_names(field.children[0]):
                        return self._match_binding_type(
                            field.children[0], name, self._record_field_types[layout][str(field.value)]
                        )
                raise self._error(f"Cannot determine match binding type for '{name}'")
            layout_name = semantic_type.name
            for field in pattern.children:
                child = field.children[0]
                field_type = self._class_field_types[layout_name][str(field.value)]
                if name in self._pattern_binding_names(child):
                    return self._match_binding_type(child, name, field_type)
        raise self._error(f"Cannot determine match binding type for '{name}'")
