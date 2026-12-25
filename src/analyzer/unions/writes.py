"""The local names that statements assign, and the ways out of a block on which they do."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from src.parser.schema import ASTNode, ASTType

# The key is the type of the statement that leaves; the types are strings.
Writes = dict[str | None, set[str]]
_EXITS = frozenset(
    {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT, ASTType.RETURN_STATEMENT, ASTType.ABORT_EXPRESSION}
)


def _nodes_under(node: Any) -> Iterator[ASTNode]:
    pending: list[Any] = [node]
    while pending:
        current = pending.pop()
        if isinstance(current, list):
            pending.extend(current)
        elif isinstance(current, ASTNode):
            yield current
            pending.extend(current.children)
            if isinstance(current.value, (ASTNode, list)):
                pending.append(current.value)


def pattern_names(pattern: ASTNode) -> set[str]:
    """Collect the names of a pattern."""
    return {
        str(node.value)
        for node in _nodes_under(pattern)
        if node.type in {ASTType.IDENTIFIER, ASTType.IDENTIFIER_PATTERN}
    }


def assigned_names(node: Any) -> set[str]:
    """Collect the local names that an assignment writes anywhere under ``node``."""
    names: set[str] = set()
    for current in _nodes_under(node):
        if current.type == ASTType.ASSIGNMENT_EXPRESSION and current.children:
            if current.children[0].type == ASTType.IDENTIFIER:
                names.add(str(current.children[0].value))
        elif current.type == ASTType.DESTRUCTURING_ASSIGNMENT and len(current.children) == 2:
            names |= pattern_names(current.children[1])
    return names


def repeated_names(loop: ASTNode, body: list[ASTNode]) -> set[str]:
    """Collect the names that a loop assigns on a path that comes back to its start."""
    return _repeated(_block_writes(body)) | assigned_names(loop.value)


def _repeated(body: Writes) -> set[str]:
    return body.get(None, set()) | body.get(ASTType.CONTINUE_STATEMENT, set())


def _add(writes: Writes, others: Writes, names: set[str]) -> None:
    for way, assigned in others.items():
        writes.setdefault(way, set()).update(assigned | names)


def _block_writes(statements: list[ASTNode]) -> Writes:
    """Give the names that the block can have assigned on each way out; ``None`` is its end."""
    writes: Writes = {}
    before: set[str] = set()
    for statement in statements:
        ways = _statement_writes(statement)
        after = ways.pop(None, None)
        _add(writes, ways, before)
        if after is None:
            return writes
        before |= after
    writes[None] = before
    return writes


def _statement_writes(node: ASTNode) -> Writes:
    if node.type in _EXITS:
        return {node.type: assigned_names(node)}
    writes: Writes = {}
    if node.type == ASTType.CONDITIONAL_STATEMENT:
        tested: set[str] = set()
        for branch in node.children:
            tested |= assigned_names(branch.value)
            _add(writes, _block_writes(branch.children), tested)
        if not any(branch.type == ASTType.ELSE_STATEMENT for branch in node.children):
            _add(writes, {None: set()}, tested)
        return writes
    if node.type == ASTType.MATCH_STATEMENT:
        tested = assigned_names(node.value)
        for arm in node.children:
            tested |= assigned_names(arm.children[1:-1])
            _add(writes, _statement_writes(arm.children[-1]), tested)
        return writes
    if node.type == ASTType.TRY_STATEMENT:
        _add(writes, _block_writes(node.value), set())
        failed = assigned_names(node.value)  # an error can leave the block at any point
        for clause in node.children:
            if clause.type == ASTType.CATCH_CLAUSE:
                _add(writes, _block_writes(clause.children), failed)
        for clause in node.children:
            if clause.type == ASTType.FINALLY_CLAUSE:
                everything = assigned_names([node.value, node.children])
                writes = {way: names | assigned_names(clause.children) for way, names in writes.items()}
                _add(writes, _block_writes(clause.children), everything)
        return writes
    names = assigned_names(node)
    if node.type in {ASTType.LOOP_STATEMENT, ASTType.FOR_STATEMENT}:
        body = _block_writes(node.children)
        stop = body.pop(ASTType.BREAK_STATEMENT, None)
        after = _repeated(body) | assigned_names(node.value)
        body.pop(None, None)
        body.pop(ASTType.CONTINUE_STATEMENT, None)
        _add(writes, body, after)
        if node.type == ASTType.FOR_STATEMENT or node.value is not None or stop is not None:
            writes[None] = after | (stop or set())
        return writes
    writes[None] = names
    if names:
        # A statement of another kind, as an `unsafe` block, can have any way out in it.
        writes.update({inner.type: names for inner in _nodes_under(node) if inner.type in _EXITS})
    return writes
