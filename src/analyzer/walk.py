"""Walk the parts of a tree that run, and not the types that it names."""

from collections.abc import Iterable, Iterator
from typing import Any

from src.parser.schema import ASTClassMethod, ASTFunctionDeclaration, ASTNode, ASTType

# The expression before the last dot or bracket, which is not a child of the access.
RECEIVERS = ("junction_receiver_expression", "junction_callable_receiver_expression")


def assigns(nodes: Iterable[Any], name: str) -> bool:
    """Tell whether code that runs here can give a local another value."""
    return any(
        node.type == ASTType.ASSIGNMENT_EXPRESSION
        and node.children[0].type == ASTType.IDENTIFIER
        and node.children[0].value == name
        or node.type == ASTType.DESTRUCTURING_ASSIGNMENT
        and any(item.value == name for item in executed_nodes([node.children[1]]))
        for node in executed_nodes(nodes)
    )


def executed_nodes(roots: Iterable[Any]) -> Iterator[ASTNode]:
    pending = list(roots)
    while pending:
        item = pending.pop()
        if isinstance(item, ASTNode):
            yield item
            pending.extend((item.value, item.children, *(item.metadata.get(key) for key in RECEIVERS)))
        elif isinstance(item, (list, tuple)):
            pending.extend(item)
        elif isinstance(item, ASTFunctionDeclaration):
            pending.extend(parameter.default for parameter in item.params)
        elif isinstance(item, ASTClassMethod):
            pending.append(item.fn)
