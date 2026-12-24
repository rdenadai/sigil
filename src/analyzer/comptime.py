"""The type of a `comptime` expression. `src/comptime` gave it a value, or the reason that it has none, before."""

from __future__ import annotations

from typing import Any

from src.analyzer.types import INT8, INT32, INT64, TO_BASE, SemanticType, TupleType, UnknownType, substitute_type
from src.comptime.shapes import key_of, type_of
from src.comptime.values import PROBLEM, SHAPE, VALUE_INTEGER, VALUE_TYPE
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


class ComptimeAnalyzerMixin:
    def _visit_ComptimeExpression(self: Any, node: ASTNode) -> ASTNode:
        if VALUE_TYPE in node.metadata:
            self._record_literal(node.children[0], {})
            self._record_type(node, self._node_type(node.children[0]))
            return node
        problem = node.metadata.get(PROBLEM)
        if problem is not None:
            raise problem
        # A value that a build embeds has no name of a refinement.
        kind = self._node_type(self._visit_expecting(node.children[0], None))
        self._record_type(node, substitute_type(kind, TO_BASE))
        return node

    def _comptime_integer(self: Any, node: ASTNode) -> int | None:
        """The integer of a `comptime` expression, or the one that stands for an integer without a value."""
        if VALUE_INTEGER in node.metadata:
            return node.metadata[VALUE_INTEGER]
        # Before the visit of the expression it has no type, and then it could be an integer.
        kind = self.node_types.get(id(node))
        is_integer = kind is None or isinstance(kind, UnknownType) or kind in _INTEGERS
        return UNKNOWN_INTEGER if PROBLEM in node.metadata and is_integer else None

    def _unknown_integers(self: Any, pattern: ASTNode, node: ASTNode) -> dict[str, int]:
        """The names of a pattern that take an integer of a `comptime` expression without a value."""
        if PROBLEM not in node.metadata:
            return {}
        found: dict[str, int] = {}
        pending = [(pattern, self.node_types.get(id(node)))]
        while pending:
            part, kind = pending.pop()
            if part.type == ASTType.IDENTIFIER_PATTERN and (kind is None or kind in _INTEGERS):
                found[str(part.value)] = UNKNOWN_INTEGER
            elif part.type == ASTType.TUPLE_PATTERN:
                fixed = isinstance(kind, TupleType) and not kind.variadic
                kinds = kind.elements if fixed else (None,) * len(part.children)
                pending.extend(zip(part.children, kinds, strict=False))
        return found

    def _record_literal(self: Any, node: ASTNode, kinds: dict[str, SemanticType]) -> None:
        """Give each part of the literal of a value its type. `kinds` has the types that are known by now."""
        if (shape := node.metadata.get(SHAPE)) is not None:
            if (key := key_of(shape)) not in kinds:
                kinds[key] = type_of(shape, self._lookup_symbol_by_codegen_name)
            self._record_type(node, kinds[key])
        for child in node.children:
            self._record_literal(child, kinds)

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
