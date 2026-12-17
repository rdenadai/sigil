"""Tag tests and member reads for union and Option values."""

from __future__ import annotations

from typing import Any, cast

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import OptionType, SemanticType, UnionType


def _selected(selected: SemanticType) -> tuple[SemanticType, ...]:
    return selected.members if isinstance(selected, UnionType) else (selected,)


class UnionMemberCodegenMixin:
    """Read the stored tag and member of a union or Option without copying or retaining it."""

    def _selected_type(self: Any, node_selected: SemanticType) -> SemanticType:
        return self._substitute_type(node_selected, self._type_substitutions)

    def _emit_member_test(self: Any, value: ir.Value, subject: SemanticType, selected: SemanticType) -> ir.Value:
        """Return whether the value's active member is one of the selected members."""
        builder = self._builder
        if isinstance(subject, OptionType):
            present = builder.extract_value(value, 0, name="option_present")
            inner = subject.inner
            if not isinstance(inner, UnionType) or set(inner.members) <= set(_selected(selected)):
                return present
            # An absent option holds a zero payload, so its tag reads as a harmless constant.
            payload = builder.extract_value(value, 1, name="option_payload")
            return builder.and_(present, self._emit_member_test(payload, inner, selected), name="option_member")
        members = cast(UnionType, subject).members
        wanted = set(_selected(selected))
        indices = [index for index, member in enumerate(members) if member in wanted]
        if len(indices) == len(members):
            return ir.Constant(ir.IntType(1), 1)
        tag = builder.extract_value(value, 0, name="union_tag")
        result = ir.Constant(ir.IntType(1), 0)
        for index in indices:
            matches = builder.icmp_unsigned("==", tag, ir.Constant(tag.type, index), name="union_tag_match")
            result = matches if index == indices[0] else builder.or_(result, matches, name="union_tag_any")
        return result

    def _emit_member_value(self: Any, value: ir.Value, subject: SemanticType, selected: SemanticType) -> ir.Value:
        """Read the selected member from a value whose tag is known to select it; the result is borrowed."""
        builder = self._builder
        if isinstance(subject, OptionType):
            payload = builder.extract_value(value, 1, name="option_member")
            if isinstance(selected, OptionType) and selected not in _selected(subject.inner):
                # A narrowed Option keeps its presence flag and narrows the inner union.
                inner = self._emit_member_value(payload, subject.inner, selected.inner)
                result = ir.Constant(self._llvm_type(selected), None)
                result = builder.insert_value(result, builder.extract_value(value, 0), 0)
                return builder.insert_value(result, inner, 1)
            if selected == subject.inner:
                return payload
            return self._emit_member_value(payload, subject.inner, selected)
        if selected == subject:
            return value
        if isinstance(selected, UnionType):
            target_type = self._llvm_type(selected)

            def convert(member_value: ir.Value, member: SemanticType) -> ir.Value:
                if member in selected.members:
                    return self._box_union_value(member_value, member, selected)
                return ir.Constant(target_type, None)

            return self._map_union_value(value, subject, selected, convert)
        return self._union_member_value(builder, value, subject, selected)
