"""The variables that a clause of a contract would change. It may not: a clause only reads values, so a program without
its proven clauses does the same."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from src.analyzer.shadowing import DECLARATIONS, PATTERNS
from src.lexer import TokenOperator
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType

_STEPS = {TokenOperator.INCREMENT, TokenOperator.DECREMENT}


def _parts(root: ASTNode) -> Iterator[tuple[ASTNode, bool]]:
    """Every node of an expression, and whether it is in a lambda."""
    pending: list[tuple[Any, bool]] = [(root, False)]
    while pending:
        item, inside = pending.pop()
        if isinstance(item, ASTNode):
            yield item, inside
            inside = inside or item.type == ASTType.LAMBDA_EXPRESSION
            pending.extend((part, inside) for part in (item.value, *item.children, *item.metadata.values()))
        elif isinstance(item, (list, tuple)):
            pending.extend((part, inside) for part in item)


def targets(node: ASTNode) -> list[ASTNode]:
    """What a node gives a new value."""
    if node.type == ASTType.ASSIGNMENT_EXPRESSION or node.type == ASTType.UNARY_EXPRESSION and node.value in _STEPS:
        return node.children[:1]
    if node.type == ASTType.DESTRUCTURING_ASSIGNMENT:
        return [part for part, _ in _parts(node.children[-1]) if part.type in PATTERNS]
    return []


def written(condition: ASTNode) -> tuple[ASTNode, str] | None:
    """The first change of a variable in a clause, with the name of that variable.

    A lambda in the clause may change its own ones.
    """
    parts = list(_parts(condition))
    own: set[str] = set()
    for node, inside in parts:
        if isinstance(node.value, ASTFunctionDeclaration):
            own.update(parameter.name for parameter in node.value.params)
        elif inside and node.type in DECLARATIONS:
            own.add(node.value.name)
        elif inside and node.type in PATTERNS:
            own.add(str(node.value))
    for node, inside in parts:
        for target in targets(node):
            name = str(target.value) if isinstance(target.value, str) else ""
            if not inside or name not in own:
                return node, name
    return None


__all__ = ["targets", "written"]
