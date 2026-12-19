"""`--fix` for unused-import: drop unused names from a `from x import a, b` that keeps a used name."""

from __future__ import annotations

import errno
import os
import re
import stat
import tempfile
from pathlib import Path

from src.lexer import Lexer
from src.linter.rules import UNUSED_IMPORT, LintDiagnostic
from src.parser import Parser
from src.parser.schema import ASTNode, ASTType

_ALIAS = re.compile(r"\s+as\s+[A-Za-z_][A-Za-z0-9_]*")


def fix_imports(source: str, findings: list[LintDiagnostic]) -> tuple[str, list[LintDiagnostic]]:
    """Return the fixed source and the findings it fixed; the source is unchanged when nothing can be fixed.

    Only the removed names and their separators change: every other character keeps its bytes.
    """
    removals: dict[int, tuple[ASTNode, list[ASTNode], list[LintDiagnostic]]] = {}
    for finding in findings:
        if finding.lint_rule is UNUSED_IMPORT and isinstance(finding.fix, tuple):
            statement, name = finding.fix
            entry = removals.setdefault(id(statement), (statement, [], []))
            entry[1].append(name)
            entry[2].append(finding)
    line_starts = _line_starts(source)
    edits: list[tuple[int, int]] = []
    fixed: list[LintDiagnostic] = []
    expected = _from_imports(source)
    for statement, unused, statement_findings in removals.values():
        spans = _statement_edits(source, line_starts, statement, unused)
        if spans and expected is not None:
            edits.extend(spans)
            fixed.extend(statement_findings)
            line = statement.children[0].token.line
            gone = {str(name.value[0]) for name in unused}
            expected[line] = [name for name in expected.get(line, []) if name not in gone]
    if not edits:
        return source, []
    result = source
    for start, end in sorted(edits, reverse=True):
        result = result[:start] + result[end:]
    # The fixed source must parse and import exactly the names that were kept.
    if _from_imports(result) != expected:
        return source, []
    return result, fixed


def _line_starts(source: str) -> list[int]:
    # The lexer numbers lines as str.splitlines() splits them.
    starts = [0]
    for line in source.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    return starts


def _statement_edits(
    source: str, line_starts: list[int], statement: ASTNode, unused: list[ASTNode]
) -> list[tuple[int, int]]:
    """The spans to delete from one import statement, or none when it would keep no name."""
    names = [child for child in statement.children if isinstance(child, ASTNode)]
    tokens = [name.token for name in names]
    if not names or any(token is None for token in tokens) or len({token.line for token in tokens}) != 1:
        return []
    removed = [any(name is candidate for candidate in unused) for name in names]
    if all(removed) or not any(removed):
        return []
    base = line_starts[tokens[0].line - 1]
    spans = []
    for name, token in zip(names, tokens, strict=True):
        start = base + token.column - 1
        original = str(name.value[0])
        if source[start : start + len(original)] != original:
            return []
        end = start + len(original)
        if alias := _ALIAS.match(source, end):
            end = alias.end()
        spans.append((start, end))
    last_kept = max(index for index, gone in enumerate(removed) if not gone)
    edits = []
    for index, gone in enumerate(removed):
        if gone and index < last_kept:
            edits.append((spans[index][0], spans[index + 1][0]))  # The name and the separator after it.
    if last_kept < len(names) - 1:
        edits.append((spans[last_kept][1], spans[-1][1]))  # The separator before the trailing names, and them.
    return edits


def _from_imports(source: str) -> dict[int, list[str]] | None:
    """The names of each `from` import by line, or None when the source does not parse."""
    lines = source.splitlines()
    try:
        parser = Parser(Lexer(filename="<fix>", lines=lines).tokenize(), lines)
        parser.parse()
    except Exception:
        return None
    return {
        node.children[0].token.line: [str(child.value[0]) for child in node.children]
        for node in parser.ast["body"]
        if isinstance(node, ASTNode) and node.type == ASTType.IMPORT_STATEMENT and node.children
    }


def write_atomically(path: Path, text: str) -> None:
    """Write `text` to a new file next to `path`, sync it, keep the mode, and rename it over `path`."""
    if not os.access(path, os.W_OK):
        # The rename would succeed in a writable folder; a read-only file says not to change it.
        raise PermissionError(errno.EACCES, "Permission denied")
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(text.encode("utf-8"))
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, stat.S_IMODE(os.stat(path).st_mode))
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
