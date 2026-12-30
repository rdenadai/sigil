"""Control rules, unreachable-code (L0003) and duplicate-match-arm (L0005), and the rules about std calls,
sql-template (L0501) and print-in-server (L0504)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import fields, is_dataclass
from typing import Any

from src.analyzer.symbols import qualified_codegen_name
from src.linter.rules import DUPLICATE_MATCH_ARM, PRINT_IN_SERVER, SQL_TEMPLATE, UNREACHABLE_CODE, LintDiagnostic
from src.parser.schema import ASTNode, ASTType
from src.specialization.nodes import walk_protected_nodes

TERMINATORS: dict[str, str] = {
    ASTType.RETURN_STATEMENT: "return",
    ASTType.BREAK_STATEMENT: "break",
    ASTType.CONTINUE_STATEMENT: "continue",
}
# Clauses that follow a block in the same child list; they are not statements of that block.
CLAUSE_TYPES = {
    ASTType.ELSE_IF_STATEMENT,
    ASTType.ELSE_STATEMENT,
    ASTType.CATCH_CLAUSE,
    ASTType.FINALLY_CLAUSE,
    ASTType.MATCH_ARM,
    ASTType.HANDLER_CLAUSE,
}
MATCH_TYPES = {ASTType.MATCH_STATEMENT, ASTType.MATCH_EXPRESSION}
CATCH_ALL = ("_",)
_SQLITE = qualified_codegen_name("std.data.sqlite", "")
# The calls that make a program answer others until somebody stops it
_SERVERS = frozenset(
    qualified_codegen_name(module, name)
    for module, name in (
        ("std.network.net", "listen"),
        ("std.network.http.server", "serve"),
        ("std.network.http.server", "serve_on"),
        ("std.network.http.blocking", "serve"),
    )
)


def structure_findings(program: list[ASTNode], source_lines: list[str]) -> list[LintDiagnostic]:
    findings: list[LintDiagnostic] = []
    for item in _items(program):
        if isinstance(item, list):
            findings.extend(_unreachable(item, source_lines))
        elif item.type in MATCH_TYPES:
            findings.extend(_duplicate_arms(item))
    return findings


def server_print_findings(analyzed: list[ASTNode]) -> list[LintDiagnostic]:
    """Report the first print of a module that starts a server. The analyzed tree has the names of the std calls."""
    nodes = list(walk_protected_nodes(analyzed))
    # A piped call keeps its name on the pipe.
    kinds = (ASTType.CALL_EXPRESSION, ASTType.PIPE_EXPRESSION)
    members = [node.metadata["pipe_member_call"] for node in nodes if "pipe_member_call" in node.metadata]
    calls = [*nodes, *walk_protected_nodes(members)]
    if not any(node.type in kinds and node.metadata.get("codegen_name") in _SERVERS for node in calls):
        return []
    methods = {id(child) for node in nodes if node.type == ASTType.CLASS_MEMBER_ACCESS for child in node.children}
    tokens = [
        node.token
        for node in nodes
        if node.type == ASTType.CALL_EXPRESSION
        and node.value == "print"
        and "codegen_name" not in node.metadata
        and id(node) not in methods
    ]
    first = min(
        (token for token in tokens if token is not None), key=lambda token: (token.line, token.column), default=None
    )
    if first is None:
        return []
    return [
        LintDiagnostic(
            "`print` in a server can wait in a buffer",
            PRINT_IN_SERVER,
            first.line,
            first.column,
            first.end_column,
            note="into a pipe or a file, the text of a busy or synchronous server arrives late",
            help="report with `log.info` of std.system.log",
        )
    ]


def sql_findings(analyzed: list[ASTNode]) -> list[LintDiagnostic]:
    """Report the values that a template puts into the SQL of std.data.sqlite. The analyzed tree has the types."""
    findings = []
    for call in walk_protected_nodes(analyzed):
        if call.type != ASTType.CALL_EXPRESSION or "sql" not in call.metadata.get("bound_argument_names", ()):
            continue
        if not getattr(call.metadata.get("receiver_type"), "name", "").startswith(_SQLITE):
            continue
        sql = call.metadata["bound_arguments"][0]
        if sql.type == ASTType.STRING_TEMPLATE and any(part.type != ASTType.STRING_LITERAL for part in sql.children):
            line, column = _start(sql)
            findings.append(
                LintDiagnostic(
                    "this SQL has a value in its text",
                    SQL_TEMPLATE,
                    line,
                    column,
                    note="a text with a quote in it can change what the statement does",
                    help="write `?` there, and give the value in the list after the SQL",
                )
            )
    return findings


def _items(value: Any) -> Iterator[ASTNode | list[Any]]:
    """Yield every node and every list in the tree, including those held in values, metadata, and dataclasses."""
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, ASTNode):
            yield current
            pending.extend((current.value, current.metadata, current.children))
        elif isinstance(current, list):
            yield current
            pending.extend(current)
        elif isinstance(current, tuple):
            pending.extend(current)
        elif isinstance(current, dict):
            pending.extend(current.values())
        elif is_dataclass(current) and not isinstance(current, type):
            pending.extend(getattr(current, field.name) for field in fields(current))


def _unreachable(sequence: list[Any], source_lines: list[str]) -> list[LintDiagnostic]:
    for index, node in enumerate(sequence[:-1]):
        if not isinstance(node, ASTNode) or node.type not in TERMINATORS:
            continue
        following = sequence[index + 1]
        if not isinstance(following, ASTNode) or following.type in CLAUSE_TYPES:
            return []
        line, _ = _start(following)
        if line is None:
            return []
        text = source_lines[line - 1] if line <= len(source_lines) else ""
        column = len(text) - len(text.lstrip()) + 1
        keyword = TERMINATORS[node.type]
        return [
            LintDiagnostic(
                "unreachable code",
                UNREACHABLE_CODE,
                line,
                column,
                len(text.rstrip()) + 1,
                note=f"`{keyword}` on line {node.token.line} leaves the block first" if node.token else None,
            )
        ]
    return []


def _start(node: ASTNode) -> tuple[int | None, int | None]:
    """The position of the first token of a node; a node's own token is not always its first one."""
    positions = [
        (current.token.line, current.token.column or 1)
        for current in _nodes(node)
        if current.token is not None and current.token.line
    ]
    return min(positions, default=(None, None))


def _nodes(node: ASTNode) -> Iterator[ASTNode]:
    pending: list[Any] = [node]
    while pending:
        current = pending.pop()
        if isinstance(current, ASTNode):
            yield current
            pending.extend((current.value, current.children))
        elif isinstance(current, list):
            pending.extend(current)


def _duplicate_arms(match: ASTNode) -> list[LintDiagnostic]:
    """Report arms whose every alternative an earlier unguarded arm already matches."""
    findings: list[LintDiagnostic] = []
    covered: dict[Any, int | None] = {}
    for arm in match.children:
        if not isinstance(arm, ASTNode) or arm.type != ASTType.MATCH_ARM or not arm.children:
            continue
        pattern = arm.children[0]
        alternatives = [_shape(alternative) for alternative in _alternatives(pattern)]
        earlier = [covered[shape] for shape in alternatives if shape in covered]
        if alternatives and len(earlier) == len(alternatives) and CATCH_ALL not in alternatives:
            line, column = _start(pattern)
            findings.append(
                LintDiagnostic(
                    "match arm duplicates an earlier arm and can never match",
                    DUPLICATE_MATCH_ARM,
                    line,
                    column,
                    note=f"the arm on line {earlier[0]} matches the same values first" if earlier[0] else None,
                )
            )
        if len(arm.children) == 2:  # No guard.
            line = arm.token.line if arm.token is not None else None
            for shape in alternatives:
                covered.setdefault(shape, line)
    return findings


def _alternatives(pattern: Any) -> list[Any]:
    while isinstance(pattern, ASTNode) and pattern.type == ASTType.BINDING_PATTERN and pattern.children:
        pattern = pattern.children[0]
    if isinstance(pattern, ASTNode) and pattern.type == ASTType.OR_PATTERN:
        return [alternative for child in pattern.children for alternative in _alternatives(child)]
    return [pattern]


def _shape(value: Any) -> Any:
    """A hashable form of a pattern that ignores positions and binding names."""
    if isinstance(value, ASTNode):
        if value.type in {ASTType.IDENTIFIER_PATTERN, ASTType.WILDCARD_PATTERN}:
            return CATCH_ALL
        if value.type == ASTType.BINDING_PATTERN and value.children:
            return _shape(value.children[0])
        if value.type == ASTType.REST_PATTERN:
            return ("..",)
        metadata = tuple(sorted((key, _shape(item)) for key, item in value.metadata.items()))
        return (str(value.type), _shape(value.value), tuple(_shape(child) for child in value.children), metadata)
    if isinstance(value, (list, tuple)):
        return tuple(_shape(item) for item in value)
    if is_dataclass(value) and not isinstance(value, type):
        return tuple(_shape(getattr(value, field.name)) for field in fields(value))
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return repr(value)
