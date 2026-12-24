"""Match patterns on union and Option subjects, and ``is`` type tests."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import OptionType, SemanticType, UnionType
from src.codegen.union_patterns.members import UnionMemberCodegenMixin
from src.parser.schema import ASTNode, ASTType


class UnionMatchCodegenMixin(UnionMemberCodegenMixin):
    """Test the tag before the member's own pattern, and bind the member, not the union."""

    def _pattern_selection(self: Any, pattern: ASTNode, subject: SemanticType) -> SemanticType | None:
        selected = pattern.metadata.get("union_select")
        if selected is None or not (isinstance(subject, (UnionType, OptionType)) or self._protocol_value_type(subject)):
            return None
        return self._selected_type(selected)

    @staticmethod
    def _selection_head(pattern: ASTNode) -> ASTNode | None:
        """Return the pattern to match on the member; None when the type test is the whole pattern."""
        if pattern.type != ASTType.TYPE_PATTERN:
            return pattern
        head = pattern.children[0]
        return None if head.type in {ASTType.WILDCARD_PATTERN, ASTType.IDENTIFIER_PATTERN} else head

    def _emit_match_pattern(self: Any, pattern: ASTNode, value: ir.Value, semantic_type) -> ir.Value:
        if pattern.metadata.get("option_absent") and isinstance(semantic_type, OptionType):
            return self._builder.not_(self._builder.extract_value(value, 0), name="option_absent")
        selected = self._pattern_selection(pattern, semantic_type)
        if selected is None:
            return super()._emit_match_pattern(pattern, value, semantic_type)  # type: ignore[misc]
        matched = self._emit_member_test(value, semantic_type, selected)
        head = self._selection_head(pattern)
        if head is None:
            return matched
        builder = self._builder
        member_block = builder.function.append_basic_block("union_member_pattern")
        merge = builder.function.append_basic_block("union_member_merge")
        mismatch = builder.block
        builder.cbranch(matched, member_block, merge)
        builder.position_at_end(member_block)
        member = self._emit_member_value(value, semantic_type, selected)
        if head is pattern:
            head_matched = super()._emit_match_pattern(pattern, member, selected)  # type: ignore[misc]
        else:
            head_matched = self._emit_match_pattern(head, member, selected)
        member_end = builder.block
        builder.branch(merge)
        builder.position_at_end(merge)
        result = builder.phi(ir.IntType(1), name="union_member_matched")
        result.add_incoming(ir.Constant(ir.IntType(1), 0), mismatch)
        result.add_incoming(head_matched, member_end)
        return result

    def _emit_match_bindings(self: Any, pattern: ASTNode, value: ir.Value, semantic_type) -> None:
        if pattern.metadata.get("option_absent") and isinstance(semantic_type, OptionType):
            return
        selected = self._pattern_selection(pattern, semantic_type)
        if selected is None:
            super()._emit_match_bindings(pattern, value, semantic_type)  # type: ignore[misc]
            return
        member = self._emit_member_value(value, semantic_type, selected)
        if pattern.type == ASTType.TYPE_PATTERN:
            self._emit_match_bindings(pattern.children[0], member, selected)
        else:
            super()._emit_match_bindings(pattern, member, selected)  # type: ignore[misc]

    def _owned_match_binding(self: Any, pattern: ASTNode, name: str, value: ir.Value, semantic_type):
        selected = self._pattern_selection(pattern, semantic_type)
        if selected is None:
            return super()._owned_match_binding(pattern, name, value, semantic_type)  # type: ignore[misc]
        member = self._emit_member_value(value, semantic_type, selected)
        if pattern.type == ASTType.TYPE_PATTERN:
            return self._owned_match_binding(pattern.children[0], name, member, selected)
        return super()._owned_match_binding(pattern, name, member, selected)  # type: ignore[misc]

    def _match_binding_type(self: Any, pattern: ASTNode, name: str, semantic_type):
        selected = self._pattern_selection(pattern, semantic_type)
        if selected is None:
            return super()._match_binding_type(pattern, name, semantic_type)  # type: ignore[misc]
        if pattern.type == ASTType.TYPE_PATTERN:
            return self._match_binding_type(pattern.children[0], name, selected)
        return super()._match_binding_type(pattern, name, selected)  # type: ignore[misc]

    def _contains_branching_pattern(self: Any, pattern: ASTNode) -> bool:
        # A member or a field of a variant is valid only once its tag matched, so OR bindings branch per alternative.
        if (
            "union_select" in pattern.metadata
            or "enum_variant" in pattern.metadata
            or pattern.metadata.get("option_absent")
        ):
            return True
        return any(self._contains_branching_pattern(child) for child in pattern.children) or super(  # type: ignore[misc]
            UnionMatchCodegenMixin, self
        )._contains_branching_pattern(pattern)

    def _emit_type_test(self: Any, node: ASTNode) -> ir.Value:
        subject_node = node.children[0]
        subject = self._substitute_type(self._node_semantic_type(subject_node), self._type_substitutions)
        value = self._emit_expression(subject_node)
        temporaries = []
        # A stored value is only read; a computed one is released after its tag is read.
        if not self._junction_expression_is_borrowed(subject_node) and (
            self._managed_runtime(subject, "release") is not None
            or self._managed_value_needs_traversal(subject)
            or self._type_ops_contains_complex(subject)
        ):
            value = self._own_expression_result(subject_node, value, subject)
            self._track_expression_temporary(value, subject)
            temporaries.append((value, subject))
        result = self._emit_member_test(value, subject, self._selected_type(node.metadata["union_select"]))
        self._release_expression_temporaries(temporaries)
        if node.value == "is not":
            result = self._builder.not_(result, name="not_member")
        return result

    def _cps_normalized_operands(self: Any, expression: ASTNode):
        if expression.type == ASTType.TYPE_TEST:
            subject = expression.children[0]
            if (
                subject.type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(subject) is not None
                or self._cps_normalized_operands(subject) is not None
                or self._cps_embedded_conditional(subject)
            ):
                # Bind the performed subject first, then test the bound value.
                return [], subject, []
            return None
        return super()._cps_normalized_operands(expression)  # type: ignore[misc]
