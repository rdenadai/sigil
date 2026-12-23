"""Error types and symbol schema for the Sigil semantic analyzer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.analyzer.symbols import source_names


class SemanticError(Exception):
    """Raised for any semantic analysis failure.

    Attributes:
        message: Human-readable description of the error.
        line: 1-based line number, if available.
        column: 1-based column number, if available.
        end_line, end_column: exclusive end of the reported span, if known.
    """

    message: str
    line: int | None
    column: int | None

    def __init__(
        self,
        message: str,
        line: int | None = None,
        column: int | None = None,
        *,
        code: str | None = None,
        note: str | None = None,
        help: str | None = None,
        end_line: int | None = None,
        end_column: int | None = None,
    ):
        message = source_names(message)
        super().__init__(message)
        self.message = message
        self.line = line
        self.column = column
        self.end_line = end_line
        self.end_column = end_column
        self.code = code
        self.note = note and source_names(note)
        self.help = help and source_names(help)

    def __str__(self) -> str:
        location = f" at line {self.line}, column {self.column}" if self.line and self.column else ""
        return f"SemanticError: {self.message}{location}"


class FollowOnError(SemanticError):
    """Stops the analysis of a value that has no type because of an error already reported; it is never shown."""


class TypeMismatchError(SemanticError):
    """Raised when a value's type is incompatible with its declared context."""

    def __str__(self) -> str:
        location = f" at line {self.line}, column {self.column}" if self.line and self.column else ""
        return f"TypeMismatchError: {self.message}{location}"


class SemanticExceptionGroup(ExceptionGroup):
    """Collected semantic errors with concise single-error compatibility text."""

    def __str__(self) -> str:
        if len(self.exceptions) == 1:
            return str(self.exceptions[0])
        return super().__str__()


@dataclass(frozen=True, slots=True)
class Symbol: ...


@dataclass(frozen=True, slots=True)
class SymbolVar(Symbol):
    """A variable or constant entry in the symbol table.

    Attributes:
        name: Identifier as written in source.
        type: ``TokenAnnotationTypes`` member.
        value: Assigned value, if known at analysis time.
        is_mutable: ``False`` for ``const`` declarations.
        is_initialized: Whether a value has been assigned.
    """

    name: str
    type: str
    value: Any = None
    is_mutable: bool = False
    is_initialized: bool = False
