"""Finding the pipes inside a piped value."""

from collections.abc import Iterator

from src.parser.schema import ASTNode, ASTType


# A member access keeps the value it reads from in its metadata, not in its children.
_RECEIVERS = ("junction_receiver_expression", "junction_callable_receiver_expression")


def outer_pipes(value: ASTNode) -> Iterator[ASTNode]:
    """Yield the pipes in an expression that are not inside another pipe."""
    pending: list[object] = [value]
    while pending:
        node = pending.pop()
        if isinstance(node, (list, tuple)):
            pending.extend(node)
        elif isinstance(node, ASTNode):
            if node.type == ASTType.PIPE_EXPRESSION:
                yield node
                continue
            pending += (node.children, node.value, *map(node.metadata.get, _RECEIVERS))


def keep_call(pipe: ASTNode, call: ASTNode) -> None:
    """Keep in `value |> f` what the analysis of `f(value)` changed, since code generation builds the call again."""
    if call.type != ASTType.CALL_EXPRESSION:
        pipe.metadata["pipe_member_call"] = call  # `value |> len` is `value.len()`.
        return
    pipe.metadata.update(call.metadata)
    pipe.children[0] = call.children[0]


__all__ = ["keep_call", "outer_pipes"]
