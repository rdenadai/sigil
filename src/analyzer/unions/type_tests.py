"""Type tests: ``e is T`` and ``e is not T`` on union and Option subjects."""

from __future__ import annotations

from src.analyzer.symbols import (
    AliasSymbol,
    ClassSymbol,
    EnumSymbol,
    HandleSymbol,
    ProtocolSymbol,
    RecordSymbol,
    RefinementSymbol,
)
from src.analyzer.types import BOOL, OptionType, SemanticType, UnionType, UnknownType
from src.analyzer.unions.members import UnionMemberMixin, remaining_type
from src.parser.schema import ASTNode, ASTType

_TYPE_SYMBOLS = (AliasSymbol, ClassSymbol, EnumSymbol, HandleSymbol, ProtocolSymbol, RecordSymbol, RefinementSymbol)


def logical_operator(node: ASTNode) -> str:
    value = node.value
    return str(getattr(value, "value", value)).lower()


class TypeTestAnalyzerMixin(UnionMemberMixin):
    """Type and narrowing facts for ``is`` tests."""

    def _visit_LogicalExpression(self, node: ASTNode) -> ASTNode:
        operator = logical_operator(node)
        if operator not in {"is", "is not"} or len(node.children) != 2:
            return super()._visit_LogicalExpression(node)  # type: ignore[misc]
        right = node.children[1]
        named = right
        if right.type in {ASTType.CLASS_MEMBER_ACCESS, ASTType.INDEX_EXPRESSION}:
            # `boxes.Item` and `boxes.Box[Item]` are expressions to the parser, like a bare name.
            named = self._ambiguous_type_argument(right) or right  # type: ignore[attr-defined]
        if named.type in {ASTType.IDENTIFIER, ASTType.GENERIC_TYPE} and self._names_type(str(named.value)):
            node.type = ASTType.TYPE_TEST
            node.value = operator
            node.metadata["test_type"] = named
            node.children = [node.children[0]]
            return self._visit_TypeTest(node)
        result = super()._visit_LogicalExpression(node)  # type: ignore[misc]
        for subject, other in ((node.children[0], right), (right, node.children[0])):
            subject_type = self._node_type(subject)
            if other.type == ASTType.NONE_LITERAL and isinstance(subject_type, UnionType):
                self._reject_none_test_on_union(subject_type, node)
        return result

    def _names_type(self, name: str) -> bool:
        if self._lookup_type_parameter(name) is not None:
            return True
        return isinstance(self.current_scope.lookup(name), _TYPE_SYMBOLS)

    def _visit_TypeTest(self, node: ASTNode) -> ASTNode:
        subject = self._visit_expecting(node.children[0], None)
        subject_type = self._node_type(subject)
        self._record_type(node, BOOL)
        if isinstance(subject_type, UnknownType):
            return node
        selected = self._resolve_member_type(node.metadata["test_type"], subject_type, node)
        node.metadata["union_select"] = selected
        self._record_narrowing_test(node, subject, subject_type, selected)
        return node

    def _record_narrowing_test(
        self, node: ASTNode, subject: ASTNode, subject_type: SemanticType, selected: SemanticType
    ) -> None:
        """Remember which local a test narrows, with its type when the test is true and when it is false."""
        if subject.type != ASTType.IDENTIFIER:
            return
        symbol = self.current_scope.lookup(str(subject.value))
        root = self._narrowing_root(symbol)  # type: ignore[attr-defined]
        if root is None:
            return
        positive: SemanticType | None = selected
        negative = remaining_type(subject_type, selected)
        if isinstance(subject_type, OptionType) and isinstance(negative, OptionType) and negative == subject_type:
            negative = None
        if node.value == "is not":
            positive, negative = negative, positive
        node.metadata["narrow_test"] = (str(subject.value), root, positive, negative)
