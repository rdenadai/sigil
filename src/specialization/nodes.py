"""Walk analyzed trees and default expressions for specialization."""

from typing import Any

from src.parser import ASTNode, ASTType


def method_slot(root: str, method_name: str) -> str:
    """Name the slot of a generic method, which has one entry in the vtable for each list of type arguments."""
    return f"{root}::{method_name}"


def walk_nodes(value: object):
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, ASTNode):
            yield current
            if current.type == ASTType.LITERAL_DECLARATION:
                continue
            if current.type == ASTType.CUSTOM_NUMERIC_LITERAL:
                expanded = current.metadata.get("expanded_expression")
                if isinstance(expanded, ASTNode):
                    pending.append(expanded)
            receiver = current.metadata.get("junction_receiver_expression")
            if isinstance(receiver, ASTNode):
                pending.append(receiver)
            if "assert_pattern" in current.metadata:  # a membership test, not a call: this runs for every node
                pending.append(current.metadata["assert_pattern"])
            pending.extend(reversed(current.children))
            if current.type in {ASTType.MATCH_EXPRESSION, ASTType.MATCH_STATEMENT} and isinstance(
                current.value, ASTNode
            ):
                pending.append(current.value)
        elif isinstance(current, dict):
            pending.extend(reversed(current.values()))
        elif isinstance(current, (list, tuple)):
            pending.extend(reversed(current))


def walk_protected_nodes(value: object):
    """Walk nodes like `walk_nodes`, and also the protected block of each `try`, which is its value."""
    pending = [value]
    while pending:
        for node in walk_nodes(pending.pop()):
            if node.type == ASTType.TRY_STATEMENT:
                pending.append(node.value)
            yield node


def _walk_ast_nodes(ast: dict[str, Any]):
    pending = list(ast.get("body", []))
    while pending:
        node = pending.pop()
        if not isinstance(node, ASTNode):
            continue
        yield node
        pipe_call = node.metadata.get("pipe_member_call")
        if isinstance(pipe_call, ASTNode):
            # The analyzed call already contains the piped value and arguments.
            pending.append(pipe_call)
            continue
        nested = node.value if isinstance(node.value, list) else (node.value,)
        pending.extend(child for child in (*nested, *node.children) if isinstance(child, ASTNode))
        for key in ("junction_receiver_expression", "junction_callable_receiver_expression"):
            receiver = node.metadata.get(key)
            if isinstance(receiver, ASTNode):
                pending.append(receiver)
        if "assert_pattern" in node.metadata:
            pending.append(node.metadata["assert_pattern"])
        if node.type == ASTType.CUSTOM_NUMERIC_LITERAL:
            expanded = node.metadata.get("expanded_expression")
            if isinstance(expanded, ASTNode):
                pending.append(expanded)
