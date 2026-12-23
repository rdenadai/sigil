"""Empty literals whose type comes from what is around them.

`[]` and `{}` have an open type until a declaration, another arm, or another element decides it. The type is known
only after all of them were visited, so it is written into the literal then; nothing is visited twice.
"""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.schema import SemanticError
from src.analyzer.open_types import close_type, common_type, is_open
from src.analyzer.types import (
    ArrayType,
    NONE,
    CollectionType,
    MapType,
    OptionType,
    SemanticType,
    TupleType,
    UnionType,
    can_assign,
)
from src.parser.schema import ASTNode, ASTType


class OpenLiteralAnalyzerMixin(AnalyzerBase):
    """Joins the types of arms and gives open literals the type that was found."""

    def _join_arms(self, arms: list[ASTNode], kinds: list[SemanticType]) -> SemanticType:
        """Return the type of a `match` or a ternary whose arms have the types `kinds`.

        An arm that is `None` makes the result an `Option` of the others. A call that returns None is not such an
        arm: it has no value to hold.
        """
        absent = [arm.type == ASTType.NONE_LITERAL for arm in arms]
        present = [kind for kind, none in zip(kinds, absent, strict=True) if not none]
        if not any(absent) or not present:
            return _join(kinds)
        result = _join(present)
        members = result.members if isinstance(result, UnionType) else (result,)
        return result if NONE in members or isinstance(result, OptionType) else OptionType(result)

    def _close_literal(self, node: ASTNode, target: SemanticType) -> None:
        """Write the type that `target` gives to the open literals inside a value."""
        kind = self._node_type(node)
        if not is_open(kind):
            return
        while isinstance(target, OptionType):
            target = target.inner
        if isinstance(target, UnionType):
            # Two lists in a union both fit `[]`, and neither is a better guess.
            fitting = [member for member in target.members if can_assign(member, close_type(kind, member))]
            if len(fitting) != 1:
                return
            target = fitting[0]
        closed = close_type(kind, target)
        for child, slot in self._open_slots(node, closed):
            self._close_literal(child, slot)
        self._record_type(node, closed)

    @staticmethod
    def _open_slots(node: ASTNode, kind: SemanticType) -> list[tuple[ASTNode, SemanticType]]:
        """The parts that give a value its type, each with the type it has when the value is a `kind`."""
        if node.type == ASTType.TERNARY_EXPRESSION:
            return [(branch, kind) for branch in node.children[1:]]
        if node.type == ASTType.MATCH_EXPRESSION:
            return [(arm.children[-1], kind) for arm in node.children]
        if node.type == ASTType.SPREAD_EXPRESSION:
            return [(node.children[0], kind)]
        if isinstance(kind, TupleType) and node.type == ASTType.TUPLE_LITERAL:
            return list(zip(node.children, kind.elements, strict=False))
        if isinstance(kind, MapType) and node.type == ASTType.MAP_LITERAL:
            return [
                pair
                for entry in node.children
                for pair in ((entry.children[0], kind.key), (entry.children[1], kind.value))
            ]
        if isinstance(kind, CollectionType) and node.type in {ASTType.LIST_LITERAL, ASTType.SET_LITERAL}:
            return [
                (child, kind if child.type == ASTType.SPREAD_EXPRESSION else kind.element) for child in node.children
            ]
        if isinstance(kind, ArrayType) and node.type == ASTType.ARRAY_LITERAL:
            return [(child, kind.element) for child in node.children]
        return []

    def _report_open_literals(self) -> None:
        """Report the empty literals that got no type, unless another error may be the reason."""
        if self.diagnostics:
            return
        for node in self._empty_literals:
            if is_open(self._node_type(node)):
                text = "[]" if node.type == ASTType.LIST_LITERAL else "{}"
                try:
                    self._raise_error(
                        f"Cannot infer the type of '{text}'",
                        node,
                        code="E0373",
                        help=f"Give it a type, as in `let empty: {_EXAMPLES[text]} = {text}`",
                    )
                except SemanticError as error:
                    self.diagnostics.append(error)


_EXAMPLES = {"[]": "list[int32]", "{}": "map[string, int32]"}


def _join(kinds: list[SemanticType]) -> SemanticType:
    result = kinds[0]
    for kind in kinds[1:]:
        result = common_type(result, kind)
    return result


__all__ = ["OpenLiteralAnalyzerMixin"]
