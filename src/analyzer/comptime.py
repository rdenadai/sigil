"""The type of a `comptime` expression. `src/comptime` gave it a value, or the reason that it has none, before."""

from __future__ import annotations

from typing import Any

from src.analyzer.types import ArrayType, SemanticType
from src.parser.schema import ASTNode, ASTType

# The arguments that a suggestion shows as the source has them.
_SHORT = {ASTType.INTEGER_LITERAL, ASTType.IDENTIFIER}


class _UnknownLength(int):
    """The length of an array that only a build knows. It equals every other one, so a check reports no mismatch."""

    def __eq__(self, other: object) -> bool:
        return isinstance(other, int)

    def __ne__(self, other: object) -> bool:
        return not isinstance(other, int)

    def __hash__(self) -> int:
        return 0

    def __str__(self) -> str:
        return "?"

    def __format__(self, specification: str) -> str:
        return "?"


UNKNOWN_LENGTH = _UnknownLength()


def depends_on_unknown_length(message: str) -> bool:
    """Whether an error compares types by their names, where an unknown length still differs from a known one."""
    return f", {UNKNOWN_LENGTH}]" in message


class ComptimeAnalyzerMixin:
    def _visit_ComptimeExpression(self: Any, node: ASTNode) -> ASTNode:
        # `src/comptime` imports the analyzer, and most programs never need it.
        from src.comptime.values import PROBLEM, VALUE_TYPE, type_of

        shape = node.metadata.get(VALUE_TYPE)
        if shape is not None:
            self._record_literal(node.children[0], kind := type_of(shape))
            self._record_type(node, kind)
            return node
        problem = node.metadata.get(PROBLEM)
        if problem is not None:
            raise problem
        self._record_type(node, self._node_type(self._visit_expecting(node.children[0], None)))
        return node

    def _record_literal(self: Any, node: ASTNode, kind: SemanticType) -> None:
        self._record_type(node, kind)
        for child in node.children:
            self._record_literal(child, kind.element if isinstance(kind, ArrayType) else kind)

    def _unknown_length(self: Any, node: ASTNode) -> int | None:
        """The length that stands for a `comptime` value that is missing, or None when none is missing."""
        if not self._ast.get("comptime_unknown") or node.type == ASTType.INTEGER_LITERAL:
            return None
        from src.comptime.values import PROBLEM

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
