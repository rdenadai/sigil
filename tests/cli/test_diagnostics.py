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


def test_explicit_diagnostic_metadata_adds_optional_v1_fields() -> None:
    exc = TypeMismatchError(
        "Cannot assign string to int32",
        line=1,
        column=5,
        code="E0303",
        note="Field 'count' is declared as int32",
        help="Pass an int32 value",
    )

    diag = diagnostics.build_diagnostic(exc, default_file="bad.sl")

    assert diag["code"] == "E0303"
    assert diag["note"] == "Field 'count' is declared as int32"
    assert diag["help"] == "Pass an int32 value"
    assert set(diag) == {
        "stage",
        "severity",
        "code",
        "message",
        "file",
        "line",
        "column",
        "endLine",
        "endColumn",
        "note",
        "help",
    }


def test_diagnostic_without_note_or_help_serializes_nulls() -> None:
    diag = diagnostics.build_diagnostic(SemanticError("Undefined variable 'x'"), default_file="bad.sl")

    assert (diag["note"], diag["help"]) == (None, None)
    assert json.loads(json.dumps(diag)) == diag


def test_semantic_error_end_span_is_serialized() -> None:
    exc = SemanticError("Undefined variable 'name'", line=2, column=5, end_line=2, end_column=9)

    diag = diagnostics.build_diagnostic(exc, default_file="bad.sl")

    assert (diag["endLine"], diag["endColumn"]) == (2, 9)


def test_text_renderer_underlines_the_whole_span() -> None:
    exc = SemanticError("Undefined variable 'name'", line=1, column=5, end_line=1, end_column=9, code="E0300")

    rendered = diagnostics.render_text([exc], file="bad.sl", source="let name = 1\n")

    assert "   |     ^^^^\n" in rendered


def test_text_renderer_shows_code_source_note_and_help() -> None:
    exc = TypeMismatchError(
        "Cannot assign string to int32",
        line=1,
        column=5,
        code="E0303",
        note="Field 'count' is declared as int32",
        help="Pass an int32 value",
    )

    rendered = diagnostics.render_text([exc], file="bad.sl", source="let x: int32 = 'bad'\n")

    assert "error[E0303]: Cannot assign string to int32" in rendered
    assert "--> bad.sl:1:5" in rendered
    assert "1 | let x: int32 = 'bad'" in rendered
    assert "   |     ^" in rendered
    assert "= note: Field 'count' is declared as int32" in rendered
    assert "= help: Pass an int32 value" in rendered


def test_text_renderer_keeps_unlocated_diagnostics_serializable() -> None:
    exc = SemanticError("Protocol conformance failed", code="E0305")

    rendered = diagnostics.render_text([exc], file="bad.sl")

    assert rendered == "error[E0305]: Protocol conformance failed\n"


def test_text_renderer_names_imported_file_even_without_a_line() -> None:
    exc = SemanticError("Protocol conformance failed")
    exc.filename = "pkg/library.sl"

    rendered = diagnostics.render_text([exc], file="main.sl")

    assert "--> pkg/library.sl" in rendered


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


def test_an_error_can_name_its_stage_severity_and_rule() -> None:
    exc = SemanticError("unused variable `x`", line=2, column=9, end_line=2, end_column=10, code="L0001")
    exc.stage = "lint"  # type: ignore[attr-defined]
    exc.severity = "warning"  # type: ignore[attr-defined]
    exc.rule = "unused-variable"  # type: ignore[attr-defined]

    diag = diagnostics.build_diagnostic(exc, default_file="main.sl")
    rendered = diagnostics.render_text([exc], file="main.sl", source="fn main() -> None:\n    let x = 1\n")

    assert (diag["stage"], diag["severity"], diag["code"], diag["rule"]) == (
        "lint",
        "warning",
        "L0001",
        "unused-variable",
    )
    assert rendered.startswith("warning[L0001]: unused variable `x`\n  --> main.sl:2:9\n")


def test_rule_key_is_absent_when_unset() -> None:
    assert "rule" not in diagnostics.build_diagnostic(SemanticError("bad"), default_file="bad.sl")
