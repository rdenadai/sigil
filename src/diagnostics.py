"""Structured diagnostics for the Sigil compiler.

Serializes lexer, parser, and analyzer errors into a stable JSON envelope for
tooling (VS Code, etc.). The envelope is a single JSON object on stdout:

    {
        "schema": "sigilc.diagnostics/1",
        "file": "src/main.py",
        "diagnostics": [
            {
                "stage": "lexer" | "parser" | "analyzer" | "lint" | "verify",
                "severity": "error" | "warning",
                "code": "E0300" | "type-mismatch" | null,
                "message": "Unterminated string literal",
                "line": 3,
                "column": 5,
                "endLine": null,
                "endColumn": null,
                "note": null,
                "help": null,
                "rule": "unused-variable"
            }
        ]
    }

The schema version lets clients reject unknown versions without parsing.
``note`` and ``help`` are optional v1 additions: clients must tolerate keys
they do not know, and a missing key means null. ``sigil lint`` adds the
``lint`` stage and the optional ``rule`` key, the rule's kebab-case name; it
sets the envelope ``file`` to null when it lints several paths. ``--verify``
adds the ``verify`` stage.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, TextIO

SCHEMA_VERSION = "sigilc.diagnostics/1"

# Lexer errors carry file/line/column either as attributes (newer code path)
# or embedded in the message text (older code path that still raises
# bare SyntaxError). Capture both shapes here.
_LEXER_LOCATION_RE = re.compile(r"at\s+(?P<file>[^:\s]+):(?P<line>\d+):(?P<column>\d+)")
_LEXER_TAB_RE = re.compile(r"Tabs are not allowed\.\s*\(line\s+(?P<line>\d+)\)")
_LEXER_INDENT_RE = re.compile(r"Unindent does not match any outer indentation level\.\s*\(line\s+(?P<line>\d+)\)")


def _from_lexer_message(message: str) -> tuple[str | None, int | None, int | None]:
    m = _LEXER_LOCATION_RE.search(message)
    if m:
        return m.group("file"), int(m.group("line")), int(m.group("column"))
    m = _LEXER_TAB_RE.search(message)
    if m:
        return None, int(m.group("line")), None
    m = _LEXER_INDENT_RE.search(message)
    if m:
        return None, int(m.group("line")), None
    return None, None, None


def _stage_and_code(exc: BaseException) -> tuple[str, str | None]:
    name = type(exc).__name__
    if isinstance(exc, SyntaxError) or name == "LexerError":
        return "lexer", None
    if name == "ParserError":
        return "parser", None
    if name == "TypeMismatchError":
        return "analyzer", "type-mismatch"
    if name == "SemanticError":
        return "analyzer", "semantic"
    return "analyzer", None


def _flatten(exc: BaseException) -> Iterable[BaseException]:
    """Yields each exception in an ExceptionGroup, recursively."""
    if isinstance(exc, BaseExceptionGroup):
        for sub in exc.exceptions:
            yield from _flatten(sub)
    else:
        yield exc


def _message(exc: BaseException) -> str:
    """Return the bare message without class prefixes or location suffixes."""
    raw = exc.msg if isinstance(exc, SyntaxError) else getattr(exc, "message", None)
    if isinstance(raw, str):
        return raw
    return str(exc)


def _optional_text(exc: BaseException, name: str) -> str | None:
    value = getattr(exc, name, None)
    return value if isinstance(value, str) and value else None


def build_diagnostic(exc: BaseException, default_file: str | None) -> dict[str, Any]:
    line = exc.lineno if isinstance(exc, SyntaxError) else getattr(exc, "line", None)
    column = exc.offset if isinstance(exc, SyntaxError) else getattr(exc, "column", None)
    file = getattr(exc, "filename", None) or default_file
    stage, code = _stage_and_code(exc)
    stage = getattr(exc, "stage", None) or stage
    code = getattr(exc, "code", None) or code

    if line is None and stage == "lexer":
        msg_file, msg_line, msg_column = _from_lexer_message(str(exc))
        if msg_line is not None:
            line = msg_line
            column = msg_column
        if file == default_file and msg_file is not None:
            file = msg_file

    severity = getattr(exc, "severity", None) or "error"
    if isinstance(exc, Warning):
        severity = "warning"

    diagnostic = {
        "stage": stage,
        "severity": severity,
        "code": code,
        "message": _message(exc),
        "file": file,
        "line": line,
        "column": column,
        "endLine": getattr(exc, "end_line", None),
        "endColumn": getattr(exc, "end_column", None),
        "note": _optional_text(exc, "note"),
        "help": _optional_text(exc, "help"),
    }
    rule = getattr(exc, "rule", None)
    if rule:
        diagnostic["rule"] = rule
    return diagnostic


def build_diagnostics(exceptions: list[BaseException], file: str | None) -> list[dict[str, Any]]:
    """Return one diagnostic object per exception, exception groups flattened."""
    return [build_diagnostic(sub, file) for exc in exceptions for sub in _flatten(exc)]


def render_text(
    exceptions: list[BaseException], file: str, source: str | None = None, paths: Mapping[str, Path] | None = None
) -> str:
    """Render diagnostics for humans; lexer and parser errors have no code and keep the legacy one-line form.

    `source` is the text of `file`, and `paths` has the files of the other names that a diagnostic can have.
    """
    rendered: list[str] = []
    sources = {file: source.splitlines() if source is not None else []}
    for exception in exceptions:
        for exc in _flatten(exception):
            diagnostic = build_diagnostic(exc, file)
            code = diagnostic["code"]
            line = diagnostic["line"]
            column = diagnostic["column"]
            diagnostic_file = diagnostic["file"]
            uncoded = code is None
            located_lexer_error = isinstance(exc, SyntaxError) and exc.lineno is not None
            if uncoded:
                message = diagnostic["message"] if located_lexer_error else str(exc)
                rendered.append(f"Error: {message}")
            else:
                rendered.append(f"{diagnostic['severity']}[{code}]: {diagnostic['message']}")
            if diagnostic_file != file or (line is not None and (not uncoded or located_lexer_error)):
                location = diagnostic_file
                if line is not None:
                    location += f":{line}"
                    if column is not None:
                        location += f":{column}"
                rendered.append(f"  --> {location}")
            if uncoded:
                continue
            if diagnostic_file not in sources:
                sources[diagnostic_file] = _read_lines((paths or {}).get(diagnostic_file))
            source_lines = sources[diagnostic_file]
            if column is not None and line is not None and 1 <= line <= len(source_lines):
                source_line = source_lines[line - 1]
                gutter_width = max(2, len(str(max(line, len(source_lines)))))
                separator = f"{'':>{gutter_width}} |"
                end_column = diagnostic["endColumn"] if diagnostic["endLine"] == line else None
                width = max(1, min(end_column or 0, len(source_line) + 1) - column)
                rendered.extend(
                    (
                        separator,
                        f"{line:>{gutter_width}} | {source_line}",
                        f"{separator} {' ' * (column - 1)}{'^' * width}",
                    )
                )
            note = getattr(exc, "note", None)
            if note:
                rendered.append(f"   = note: {note}")
            help_text = getattr(exc, "help", None)
            if help_text:
                rendered.append(f"   = help: {help_text}")
    return "\n".join(rendered) + ("\n" if rendered else "")


def _read_lines(path: Path | None) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").splitlines() if path is not None else []
    except (OSError, UnicodeError):
        return []  # The error is complete without its source line.


def emit(
    exceptions: list[BaseException],
    file: str | None,
    out: TextIO | None = None,
) -> None:
    """Serialize exceptions as the diagnostic envelope and write it to ``out``.

    ``out`` resolves to the current ``sys.stdout`` when omitted. The default is
    resolved at call time (not import time) so callers that monkey-patch
    ``sys.stdout`` (e.g. ``capsys``) still capture the output.
    """
    target = sys.stdout if out is None else out
    payload = {
        "schema": SCHEMA_VERSION,
        "file": file,
        "diagnostics": build_diagnostics(exceptions, file),
    }
    target.write(json.dumps(payload, indent=2))
    target.write("\n")
    target.flush()
