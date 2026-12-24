"""The type of a `comptime` expression. `src/comptime` gave it a value, or the reason that it has none, before."""

from __future__ import annotations

from typing import Any

from src.analyzer.types import INT8, INT32, INT64, ArrayType, SemanticType, UnknownType
from src.comptime.values import PROBLEM, VALUE_INTEGER, VALUE_TYPE, type_of
from src.parser.schema import ASTNode, ASTType

# The arguments that a suggestion shows as the source has them.
_SHORT = {ASTType.INTEGER_LITERAL, ASTType.IDENTIFIER}
_INTEGERS = {INT8, INT32, INT64}


class _Unknown(int):
    """An integer that only a build knows. No limit excludes it, so a check reports nothing that a value could avoid."""

    __slots__ = ()

    def __eq__(self, other: object) -> bool:
        return other is self

    def __ne__(self, other: object) -> bool:
        return not self == other

    def __hash__(self) -> int:
        return 0

    def __lt__(self, other: int) -> bool:
        return False

    __gt__ = __lt__

    def __le__(self, other: int) -> bool:
        return True

    __ge__ = __le__

    def __neg__(self) -> int:
        return self

    def __add__(self, other: int) -> int:
        return self

    def __str__(self) -> str:
        return "?"

    def __format__(self, specification: str) -> str:
        return "?"


class _UnknownLength(_Unknown):
    """The length of an array that only a build knows. It equals every other one, so a check reports no mismatch."""

    __slots__ = ()

    def __eq__(self, other: object) -> bool:
        return isinstance(other, int)

    __hash__ = _Unknown.__hash__


UNKNOWN_INTEGER = _Unknown()
UNKNOWN_LENGTH = _UnknownLength()


def merged_integer(*values: int | None) -> int | None:
    """What a variable holds after paths that end with these values: a known integer, when it is the same on each."""
    known = {value for value in values if value is not UNKNOWN_INTEGER}
    if not values or None in known or len(known) > 1:
        return None
    return UNKNOWN_INTEGER if UNKNOWN_INTEGER in values else known.pop()


def _without_refinement(kind: SemanticType) -> SemanticType:
    """The type of a value that a build embeds, which has no name of a refinement."""
    if isinstance(kind, ArrayType):
        return ArrayType(_without_refinement(kind.element), kind.length)
    return kind.wide or kind


class ComptimeAnalyzerMixin:
    def _visit_ComptimeExpression(self: Any, node: ASTNode) -> ASTNode:
        shape = node.metadata.get(VALUE_TYPE)
        if shape is not None:
            self._record_literal(node.children[0], kind := type_of(shape))
            self._record_type(node, kind)
            return node
        problem = node.metadata.get(PROBLEM)
        if problem is not None:
            raise problem
        self._record_type(node, _without_refinement(self._node_type(self._visit_expecting(node.children[0], None))))
        return node

    def _comptime_integer(self: Any, node: ASTNode) -> int | None:
        """The integer of a `comptime` expression, or the one that stands for an integer without a value."""
        if VALUE_INTEGER in node.metadata:
            return node.metadata[VALUE_INTEGER]
        # Before the visit of the expression it has no type, and then it could be an integer.
        kind = self.node_types.get(id(node))
        is_integer = kind is None or isinstance(kind, UnknownType) or kind in _INTEGERS
        return UNKNOWN_INTEGER if PROBLEM in node.metadata and is_integer else None

    def _record_literal(self: Any, node: ASTNode, kind: SemanticType) -> None:
        self._record_type(node, kind)
        for child in node.children:
            self._record_literal(child, kind.element if isinstance(kind, ArrayType) else kind)

    def _unknown_length(self: Any, node: ASTNode) -> int | None:
        """The length that stands for a `comptime` value that is missing, or None when none is missing."""
        if not self._ast.get("comptime_unknown") or node.type == ASTType.INTEGER_LITERAL:
            return None
        pending = [node]
        while pending:
            part = pending.pop()
            if part.type == ASTType.COMPTIME_EXPRESSION and (problem := part.metadata.get(PROBLEM)):
                raise problem
            pending.extend(part.children)
        return UNKNOWN_LENGTH

    def _comptime_help(self: Any, node: ASTNode) -> str | None:
        """Suggest `comptime` where a call, or a constant made by one, stands for a value that must be known."""
        owner = ""
        if node.type == ASTType.IDENTIFIER:
            for item in map(self._decorated_declaration, self._ast.get("body", [])):
                if item.type == ASTType.CONSTANT_DECLARATION and item.value.name == node.value:
                    owner = f" as the value of '{node.value}'"
                    node = item.children[0]
                    break
        if node.type != ASTType.CALL_EXPRESSION or not isinstance(node.value, str):
            return None
        arguments = ", ".join(str(child.value) if child.type in _SHORT else "..." for child in node.children)
        return f"Write `comptime {node.value}({arguments})`{owner} to compute it at compile time"
