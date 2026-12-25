"""Type tests: ``e is T`` and ``e is not T`` on union and Option subjects, and tests for None on an Option."""

from __future__ import annotations

from collections.abc import Callable

from src.analyzer.open_types import is_open
from src.analyzer.symbols import (
    AliasSymbol,
    ClassSymbol,
    EnumSymbol,
    HandleSymbol,
    ProtocolSymbol,
    RecordSymbol,
    RefinementSymbol,
)
from src.analyzer.type_parts import subject_members
from src.analyzer.types import BOOL, NONE, OptionType, SemanticType, UnionType, UnknownType, is_json
from src.analyzer.unions.members import UnionMemberMixin, remaining_type
from src.analyzer.unions.protocol_tests import hides_type
from src.parser.schema import ASTNode, ASTType

_TYPE_SYMBOLS = (AliasSymbol, ClassSymbol, EnumSymbol, HandleSymbol, ProtocolSymbol, RecordSymbol, RefinementSymbol)
_NONE_TESTS = {"is", "is not", "==", "!="}


def logical_operator(node: ASTNode) -> str:
    value = node.value
    return str(getattr(value, "value", value)).lower()


def _alternatives(pattern: ASTNode) -> list[ASTNode]:
    if pattern.type == ASTType.BINDING_PATTERN:
        return _alternatives(pattern.children[0])
    if pattern.type == ASTType.OR_PATTERN:
        return [part for alternative in pattern.children for part in _alternatives(alternative)]
    return [pattern]


class TypeTestAnalyzerMixin(UnionMemberMixin):
    """Type and narrowing facts for ``is`` tests."""

    def _visit_LogicalExpression(self, node: ASTNode) -> ASTNode:
        operator = logical_operator(node)
        if operator in _NONE_TESTS and len(node.children) == 2:
            left, right = node.children
            if ASTType.NONE_LITERAL in (left.type, right.type):
                return self._visit_none_test(node, left if right.type == ASTType.NONE_LITERAL else right)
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
        return super()._visit_LogicalExpression(node)  # type: ignore[misc]

    def _visit_none_test(self, node: ASTNode, subject: ASTNode) -> ASTNode:
        """``x is None`` and ``x == None``: an Option that is not None has the type of its value."""
        name = str(subject.value) if subject.type == ASTType.IDENTIFIER else None
        node.metadata.pop("narrow_test", None)
        hooks = self._narrowing_hooks()  # type: ignore[attr-defined]

        def read(visit: Callable[[], ASTNode]) -> ASTNode:
            visited = visit()
            self._read_as_option(subject)
            return visited

        hooks[id(subject)] = read
        try:
            result = super()._visit_LogicalExpression(node)  # type: ignore[misc]
        finally:
            hooks.pop(id(subject), None)
        subject_type = self._node_type(subject)
        if isinstance(subject_type, UnionType) and logical_operator(node) in {"is", "is not"}:
            self._reject_none_test_on_union(subject_type, node)
        # A Json keeps its type: its methods belong to the whole type, which has null as one of its values.
        if name is None or not isinstance(subject_type, OptionType) or is_json(subject_type):
            return result
        root = self._narrowing_root(self.current_scope.lookup(name))  # type: ignore[attr-defined]
        if root is not None and subject_type.inner != NONE and not is_open(subject_type.inner):
            present, absent = subject_type.inner, None
            facts = (absent, present) if logical_operator(node) in {"is", "=="} else (present, absent)
            node.metadata["narrow_test"] = (name, root, *facts)
        return result

    def _read_as_option(self, node: ASTNode) -> None:
        """Take a visited operand that has to be an Option.

        A name that is known not to be None becomes an Option again there, so `x ?? y` stays correct when somebody
        adds a test in front of it.
        """
        kind = self._node_type(node)
        symbol = self.current_scope.lookup(str(node.value)) if node.type == ASTType.IDENTIFIER else None
        declared = getattr(getattr(symbol, "original", None), "type", None)
        if not isinstance(declared, OptionType) or is_json(declared) or isinstance(kind, UnknownType):
            return
        if not isinstance(kind, OptionType) or is_json(kind):
            self._wrap_conversion(node, kind)  # type: ignore[attr-defined]
            self._record_type(node, OptionType(kind))

    def _visit_match_subject(self, node: ASTNode) -> ASTNode:
        """Visit the subject of a match, whose arms can test a narrowed name for None or for a type."""
        subject = self._visit_expecting(node.value, None)
        patterns = [arm.children[0] for arm in node.children]
        parts = [part for pattern in patterns for part in _alternatives(pattern)]
        tested = [part.metadata["pattern_type"] for part in parts if part.type == ASTType.TYPE_PATTERN]
        if any(part.type == ASTType.NONE_LITERAL for part in parts) or (
            tested
            and self._names_the_whole(self._node_type(subject), tested)
            and self._is_irrefutable_pattern(patterns[-1])  # type: ignore[attr-defined]
        ):
            self._read_as_option(node.value)
        return subject

    def _names_the_whole(self, kind: SemanticType, tested: list[ASTNode]) -> bool:
        """Whether a test can only be for the type of the value itself, which an Option of it answers.

        A union has members to test for, and so has the value of a protocol: the classes and records behind it.
        """
        if hides_type(kind):
            return any(self._pattern_type(node, kind) == kind for node in tested)  # type: ignore[attr-defined]
        return subject_members(kind) is None

    def _names_type(self, name: str) -> bool:
        if self._lookup_type_parameter(name) is not None:
            return True
        return isinstance(self.current_scope.lookup(name), _TYPE_SYMBOLS)

    def _visit_TypeTest(self, node: ASTNode) -> ASTNode:
        subject = node.children[0]
        name = str(subject.value) if subject.type == ASTType.IDENTIFIER else None
        subject = self._visit_expecting(subject, None)
        if name is not None and self._names_the_whole(self._node_type(subject), [node.metadata["test_type"]]):
            self._read_as_option(subject)
        subject_type = self._node_type(subject)
        self._record_type(node, BOOL)
        if isinstance(subject_type, UnknownType):
            return node
        selected = self._resolve_member_type(node.metadata["test_type"], subject_type, node)
        node.metadata["union_select"] = selected
        self._record_narrowing_test(node, name, subject_type, selected)
        return node

    def _record_narrowing_test(
        self, node: ASTNode, name: str | None, subject_type: SemanticType, selected: SemanticType
    ) -> None:
        """Remember which local a test narrows, with its type when the test is true and when it is false."""
        if name is None:
            return
        symbol = self.current_scope.lookup(name)
        root = self._narrowing_root(symbol)  # type: ignore[attr-defined]
        if root is None:
            return
        positive: SemanticType | None = selected
        negative = remaining_type(subject_type, selected)
        if isinstance(subject_type, OptionType) and isinstance(negative, OptionType) and negative == subject_type:
            negative = None
        if node.value == "is not":
            positive, negative = negative, positive
        node.metadata["narrow_test"] = (name, root, positive, negative)
