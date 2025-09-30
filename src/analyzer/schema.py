from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class SemanticError(Exception):
    message: str
    line: int | None
    column: int | None

    def __init__(
        self,
        message: str,
        line: int | None = None,
        column: int | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.line = line
        self.column = column

    def __str__(self) -> str:
        location = f" at line {self.line}, column {self.column}" if self.line and self.column else ""
        return f"SemanticError: {self.message}{location}"


class TypeMismatchError(SemanticError):
    def __str__(self) -> str:
        location = f" at line {self.line}, column {self.column}" if self.line and self.column else ""
        return f"TypeMismatchError: {self.message}{location}"


@dataclass(frozen=True, slots=True)
class Symbol: ...


@dataclass(frozen=True, slots=True)
class SymbolVar(Symbol):
    name: str
    type: str
    value: Any = None
    is_mutable: bool = False
    is_initialized: bool = False
