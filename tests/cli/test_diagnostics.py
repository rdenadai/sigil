"""Tests for the diagnostic envelope used by the VS Code extension."""

from __future__ import annotations

import io
import json
import sys

from src import diagnostics
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.parser.schema import ParserError


def test_emit_resolves_stdout_at_call_time(monkeypatch) -> None:
    """``emit`` must read ``sys.stdout`` on each call so capsys/monkeypatch works."""
    buf = io.StringIO()
    monkeypatch.setattr(sys, "stdout", buf)

    diagnostics.emit([], file="x.sl")

    assert buf.getvalue() != ""
    payload = json.loads(buf.getvalue())
    assert payload["schema"] == diagnostics.SCHEMA_VERSION
    assert payload["diagnostics"] == []


def test_emit_writes_to_explicit_out() -> None:
    """Passing ``out=`` writes to that file, not to sys.stdout."""
    real = io.StringIO()
    fake = io.StringIO()

    diagnostics.emit([], file="x.sl", out=fake)

    assert fake.getvalue() != ""
    assert real.getvalue() == ""


def test_parser_error_uses_structured_fields() -> None:
    exc = ParserError(
        "Expected identifier",
        type="IDENTIFIER",
        value=None,
        line=3,
        column=5,
    )

    diag = diagnostics.build_diagnostic(exc, default_file="bad.sl")

    assert diag["stage"] == "parser"
    assert diag["message"] == "Expected identifier"
    assert diag["line"] == 3
    assert diag["column"] == 5


def test_semantic_error_uses_structured_fields() -> None:
    exc = SemanticError("Undefined variable 'x'", line=7, column=4)

    diag = diagnostics.build_diagnostic(exc, default_file="bad.sl")

    assert diag["stage"] == "analyzer"
    assert diag["code"] == "semantic"
    assert diag["message"] == "Undefined variable 'x'"
    assert diag["line"] == 7
    assert diag["column"] == 4


def test_type_mismatch_error_uses_structured_code() -> None:
    exc = TypeMismatchError("Cannot assign string to int32", line=2, column=8)

    diag = diagnostics.build_diagnostic(exc, default_file="bad.sl")

    assert diag["stage"] == "analyzer"
    assert diag["code"] == "type-mismatch"


def test_lexer_message_with_file_line_column_regex() -> None:
    exc = SyntaxError(
        "Invalid casing for reserved word 'Int' at foo.sl:4:7",
    )

    diag = diagnostics.build_diagnostic(exc, default_file="bad.sl")

    assert diag["stage"] == "lexer"
    assert diag["line"] == 4
    assert diag["column"] == 7
    assert diag["file"] == "foo.sl"


def test_lexer_message_without_location_stays_null() -> None:
    exc = SyntaxError("Unterminated string literal starting at column 9")

    diag = diagnostics.build_diagnostic(exc, default_file="bad.sl")

    assert diag["stage"] == "lexer"
    assert diag["line"] is None
    assert diag["column"] is None


def test_emit_flattens_exception_group() -> None:
    """Nested ExceptionGroups surface all leaves, not the outer wrapper."""
    inner_a = ParserError("first", line=1, column=1)
    inner_b = ParserError("second", line=2, column=2)
    group = ExceptionGroup("outer", [inner_a, inner_b])
    out = io.StringIO()

    diagnostics.emit([group], file="bad.sl", out=out)

    payload = json.loads(out.getvalue())
    msgs = [d["message"] for d in payload["diagnostics"]]
    assert msgs == ["first", "second"]
