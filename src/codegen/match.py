"""LLVM lowering for structural match expressions and statements."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import BOOL, COMPLEX, FLOAT32, FLOAT64, INT8, INT32, INT64, STRING, ResultType, TupleType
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
            self._release_managed(self._builder.load(subject_slot, name="match_subject_to_release"), subject_type)

    def _emit_match_expression(self, node: ASTNode, expected_type=None) -> ir.Value:
        subject_type = self._analysis["node_types"][id(node.value)]
        result_semantic_type = expected_type or self._analysis["node_types"][id(node)]  # type: ignore[attr-defined]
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
        result_type = self._llvm_type(expected_type or self._analysis["node_types"][id(node)])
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
        subject_type = self._analysis["node_types"][id(node.value)]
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

    def _emit_match_pattern(self, pattern: ASTNode, value: ir.Value, semantic_type) -> ir.Value:
        if pattern.type == ASTType.RESULT_PATTERN:
            if not isinstance(semantic_type, ResultType):
                raise self._error("Result pattern requires a Result value")
            expected_tag = 1 if pattern.value == "Ok" else 0
            tag = self._builder.extract_value(value, 0, name="match_result_tag")
            tag_match = self._builder.icmp_unsigned(
                "==", tag, ir.Constant(ir.IntType(8), expected_tag), name="match_result_tag_match"
            )
            payload_index = 1 if pattern.value == "Ok" else 2
            payload = self._builder.extract_value(value, payload_index, name="match_result_payload")
            payload_match = self._emit_match_pattern(
                pattern.children[0], payload, semantic_type.success if pattern.value == "Ok" else semantic_type.error
            )
            return self._builder.and_(tag_match, payload_match, name="match_result_pattern")
        if pattern.type in {ASTType.WILDCARD_PATTERN, ASTType.IDENTIFIER_PATTERN}:
            return ir.Constant(ir.IntType(1), 1)
        if pattern.type == ASTType.BINDING_PATTERN:
            return self._emit_match_pattern(pattern.children[0], value, semantic_type)
        if pattern.type == ASTType.OR_PATTERN:
            result = ir.Constant(ir.IntType(1), 0)
            for alternative in pattern.children:
                result = self._builder.or_(result, self._emit_match_pattern(alternative, value, semantic_type))
            return result
        if pattern.type == ASTType.TUPLE_PATTERN:
            if not isinstance(semantic_type, TupleType):
                raise self._error("Tuple match pattern requires a tuple value")
            result = ir.Constant(ir.IntType(1), 1)
            for index, child in enumerate(pattern.children):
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
        if pattern.type == ASTType.TUPLE_PATTERN:
            for index, child in enumerate(pattern.children):
                child_value = self._builder.extract_value(value, index, name="match_tuple_binding")
                self._emit_match_bindings(child, child_value, semantic_type.elements[index])
            return
        if pattern.type != ASTType.STRUCT_PATTERN:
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
        if pattern.type == ASTType.IDENTIFIER_PATTERN:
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
                child_value = self._builder.extract_value(value, index, name="match_binding_element")
                result = self._match_binding_value(child, name, child_value, semantic_type.elements[index])
                if result is not None:
                    return result
        if pattern.type == ASTType.STRUCT_PATTERN:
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
        if pattern.type == ASTType.TUPLE_PATTERN and isinstance(semantic_type, TupleType):
            for child, child_type in zip(pattern.children, semantic_type.elements, strict=True):
                if name in self._pattern_binding_names(child):
                    return self._match_binding_type(child, name, child_type)
        if pattern.type == ASTType.STRUCT_PATTERN:
            layout_name = semantic_type.name
            for field in pattern.children:
                child = field.children[0]
                field_type = self._class_field_types[layout_name][str(field.value)]
                if name in self._pattern_binding_names(child):
                    return self._match_binding_type(child, name, field_type)
        raise self._error(f"Cannot determine match binding type for '{name}'")
