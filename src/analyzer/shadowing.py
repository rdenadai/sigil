"""Give a local of a `try`, `catch` or `finally` block its own name when it hides a name of the enclosing scope.

Code generation splits these blocks over several LLVM functions and exits, where a local is found by its name.
"""

from collections.abc import Callable, Iterable
from dataclasses import fields, is_dataclass
from typing import Any

from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType

DECLARATIONS = {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION, ASTType.FUNCTION_DECLARATION}
PATTERNS = {ASTType.BINDING_PATTERN, ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN}
# Nodes whose value is the name of a variable, not of a member, an argument or a literal.
NAMES = {
    ASTType.BINDING_PATTERN,
    ASTType.CALL_EXPRESSION,
    ASTType.CLASS_MEMBER_ACCESS,
    ASTType.IDENTIFIER,
    ASTType.IDENTIFIER_PATTERN,
    ASTType.REST_PATTERN,
}


def rename_hidden_names(statements: list[ASTNode], is_hidden: Callable[[str], bool]) -> dict[str, str]:
    """Rename each hiding declaration and its uses in place; return the source name of each new name."""
    renamed = {}
    for index, statement in enumerate(statements):
        for name in _declared_names(statement):
            if not is_hidden(name) or name == "_":
                continue
            # The position tells two hiding declarations apart and keeps the generated code the same in every build.
            unique = f".sigil.block.{statement.token.line}.{statement.token.column}.{name}"
            renamed[unique] = name
            if statement.type == ASTType.DESTRUCTURING_DECLARATION:
                _rename([statement.children[-1]], name, unique)
            else:
                declaration = _undecorated(statement)
                declaration.value.name = unique
                if declaration.type == ASTType.FUNCTION_DECLARATION:
                    _rename([declaration], name, unique)
            _rename(statements[index + 1 :], name, unique)
    return renamed


def _undecorated(statement: ASTNode) -> ASTNode:
    while statement.type == ASTType.DECORATOR and statement.children:
        statement = statement.children[0]
    return statement


def _declared_names(statement: ASTNode) -> list[str]:
    statement = _undecorated(statement)
    if statement.type in DECLARATIONS:
        return [statement.value.name]
    names = []
    pending = [statement.children[-1]] if statement.type == ASTType.DESTRUCTURING_DECLARATION else []
    while pending:
        pattern = pending.pop()
        if pattern.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN}:
            names.append(str(pattern.value))
        pending.extend(pattern.children)
    return names


def _rename(roots: list[ASTNode], name: str, unique: str) -> None:
    pending: list[Any] = list(roots)
    while pending:
        item = pending.pop()
        if isinstance(item, ASTNode):
            pending.extend(_visible_parts(item, name))
            if item.type in NAMES and item.value == name:
                item.value = unique
            elif item.type in DECLARATIONS and item.value.name == name:
                item.value.name = unique
        elif isinstance(item, (list, tuple)):
            pending.extend(item)
        elif type(item).__module__ == ASTNode.__module__ and is_dataclass(item):
            pending.extend(getattr(item, field.name) for field in fields(item))


def uses_variable(root: ASTNode, name: str) -> bool:
    """Whether an expression reads a variable of the scope around it."""
    pending: list[Any] = [root]
    while pending:
        item = pending.pop()
        if isinstance(item, ASTNode):
            if item.type in NAMES and item.value == name:
                return True
            if item.type != ASTType.MATCH_ARM or not _binds(item.children[0], name):
                pending.extend(_visible_parts(item, name))
        elif isinstance(item, (list, tuple)):
            pending.extend(item)
    return False


def _binds(pattern: ASTNode, name: str) -> bool:
    return (pattern.type in PATTERNS and pattern.value == name) or any(_binds(part, name) for part in pattern.children)


def _visible_parts(node: ASTNode, name: str) -> Iterable[Any]:
    """Return the parts of a node where the name still means the same variable."""
    if isinstance(node.value, ASTFunctionDeclaration) and name in {param.name for param in node.value.params}:
        return [param.default for param in node.value.params]
    if node.type == ASTType.HANDLER_CLAUSE and name in node.value[2]:
        return ()
    if node.type == ASTType.CLASS_MEMBER_ACCESS:
        return [*_member_parts(node.children), *node.metadata.values()]
    if node.type == ASTType.SAFE_MEMBER_EXPRESSION:
        return [node.children[0], *_member_parts(node.children[1:])]
    return [node.value, node.children, *node.metadata.values()]


def _member_parts(members: list[ASTNode]) -> list[Any]:
    """Skip the member names of a chain, which are not variables."""
    parts: list[Any] = []
    pending = list(members)
    while pending:
        member = pending.pop()
        if member.type == ASTType.CLASS_MEMBER_ACCESS:
            pending.extend(member.children)
        elif member.type == ASTType.CALL_EXPRESSION:
            parts.append(member.children)
        elif member.type != ASTType.IDENTIFIER:
            parts.append(member)
    return parts
