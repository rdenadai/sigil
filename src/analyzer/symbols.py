"""Semantic symbols, lexical scopes, built-ins, and module registries."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.analyzer.types import FunctionType, SemanticType, UnknownType


@dataclass(slots=True)
class Symbol:
    name: str
    type: SemanticType


@dataclass(slots=True)
class VariableSymbol(Symbol):
    value: Any = None
    compile_time_integer: int | None = None
    is_mutable: bool = False
    is_initialized: bool = False


@dataclass(slots=True)
class FunctionSymbol(Symbol):
    signature: FunctionType = field(default_factory=lambda: FunctionType("callable"))
    declaration: Any = None
    is_static: bool = False
    is_abstract: bool = False
    type_parameters: tuple[str, ...] = ()
    type_parameter_bounds: tuple[str | Any | None, ...] = ()
    is_builtin: bool = False


@dataclass(slots=True)
class ClassSymbol(Symbol):
    bases: tuple[str, ...] = ()
    mro: tuple[str, ...] = ()
    base_types: tuple[SemanticType, ...] = ()
    base_substitutions: tuple[dict[str, SemanticType], ...] = ()
    attributes: dict[str, VariableSymbol] = field(default_factory=dict)
    methods: dict[str, FunctionSymbol] = field(default_factory=dict)
    type_parameters: tuple[str, ...] = ()
    type_parameter_bounds: tuple[str | Any | None, ...] = ()
    protocol_implementations: dict[str, SemanticType] = field(default_factory=dict)
    protocol_specializations: dict[str, dict[tuple[SemanticType, ...], SemanticType]] = field(default_factory=dict)
    is_abstract: bool = False


@dataclass(slots=True)
class RecordSymbol(Symbol):
    fields: dict[str, VariableSymbol] = field(default_factory=dict)
    type_parameters: tuple[str, ...] = ()
    type_parameter_bounds: tuple[str | Any | None, ...] = ()
    protocol_implementations: dict[str, SemanticType] = field(default_factory=dict)
    protocol_specializations: dict[str, dict[tuple[SemanticType, ...], SemanticType]] = field(default_factory=dict)


@dataclass(slots=True)
class ProtocolSymbol(Symbol):
    attributes: dict[str, VariableSymbol] = field(default_factory=dict)
    methods: dict[str, FunctionSymbol] = field(default_factory=dict)
    associated_types: tuple[str, ...] = ()
    type_parameters: tuple[str, ...] = ()
    type_parameter_bounds: tuple[str | Any | None, ...] = ()


@dataclass(slots=True)
class ModuleSymbol(Symbol):
    members: dict[str, Symbol] = field(default_factory=dict)


class SymbolTable:
    """Lexical scope with local declaration checks and parent lookup."""

    def __init__(self, enclosing_scope: SymbolTable | None = None) -> None:
        self._symbols: dict[str, Symbol] = {}
        self.enclosing_scope = enclosing_scope

    @property
    def symbols(self) -> dict[str, Symbol]:
        return self._symbols

    def define(self, name: str, value: Symbol) -> None:
        self._symbols[name] = value

    def contains_local(self, name: str) -> bool:
        return name in self._symbols

    def lookup(self, name: str) -> Symbol | None:
        symbol = self._symbols.get(name)
        if symbol is not None:
            return symbol
        if self.enclosing_scope is not None:
            return self.enclosing_scope.lookup(name)
        return None

    def child(self) -> SymbolTable:
        return SymbolTable(enclosing_scope=self)


def unknown_symbol(name: str) -> VariableSymbol:
    return VariableSymbol(name=name, type=UnknownType(f"unresolved symbol: {name}"))


__all__ = [
    "ClassSymbol",
    "FunctionSymbol",
    "ModuleSymbol",
    "ProtocolSymbol",
    "RecordSymbol",
    "Symbol",
    "SymbolTable",
    "VariableSymbol",
    "unknown_symbol",
]
