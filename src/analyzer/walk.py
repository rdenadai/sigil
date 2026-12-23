"""Walk the parts of a tree that run, and not the types that it names."""

from collections.abc import Iterable, Iterator
from typing import Any

from src.parser.schema import ASTClassMethod, ASTFunctionDeclaration, ASTNode

# The expression before the last dot or bracket, which is not a child of the access.
RECEIVERS = ("junction_receiver_expression", "junction_callable_receiver_expression")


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
