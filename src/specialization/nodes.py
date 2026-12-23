"""Walk analyzed trees and default expressions for specialization."""

from typing import Any

from src.analyzer.types import substitute_type
from src.parser import ASTNode, ASTType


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


def _walk_default_nodes(default: ASTNode, substitutions: dict[str, Any]):
    pending = [(default, substitutions)]
    seen = set()
    while pending:
        node, bindings = pending.pop()
        key = (id(node), tuple(sorted(bindings.items())))
        if key in seen:
            continue
        seen.add(key)
        yield node, bindings
        if isinstance(node.value, ASTNode):
            pending.append((node.value, bindings))
        pending.extend((child, bindings) for child in node.children if isinstance(child, ASTNode))
        expanded = node.metadata.get("expanded_expression")
        if isinstance(expanded, ASTNode):
            pending.append((expanded, bindings))
        nested_bindings = {
            **bindings,
            **{
                name: substitute_type(kind, bindings)
                for name, kind in node.metadata.get("default_type_substitutions", {}).items()
            },
        }
        pending.extend(
            (argument, nested_bindings)
            for argument, omitted in zip(
                node.metadata.get("bound_arguments", ()),
                node.metadata.get("bound_argument_defaults", ()),
                strict=False,
            )
            if omitted and isinstance(argument, ASTNode)
        )
