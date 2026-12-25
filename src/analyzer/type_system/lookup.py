"""Lookup of the declaration of a type or of a codegen name, in the scopes and in the other modules."""

from __future__ import annotations

from typing import Any

from src.analyzer.symbols import FunctionSymbol, ModuleSymbol, Symbol, SymbolTable, VariableSymbol


class DeclarationLookupMixin:
    """Find the symbol that declares a type, also where its name is hidden or belongs to another module."""

    def _lookup_symbol_by_codegen_name(self: Any, name: str) -> Symbol | None:
        """Return the symbol with this codegen name: one of another module, or else of the nearest scope."""
        symbol = self._module_symbols().get(name)
        scope: SymbolTable | None = self.current_scope
        while symbol is None and scope is not None:
            # A module that an import binds holds only symbols of `self.modules`.
            symbol = next((item for item in reversed(scope.symbols.values()) if item.codegen_name == name), None)
            scope = scope.enclosing_scope
        return symbol

    def _module_symbols(self: Any) -> dict[str | None, Symbol]:
        """Index what the other modules declare by codegen name; the last module has priority.

        A module is complete when it is added, and none is replaced. The analysis of the whole program sees the
        modules that were added after this one, so their number tells whether the index is still valid.
        """
        count, index = self._module_symbol_index
        if count != len(self.modules):
            index = {}
            seen: set[int] = set()
            pending = list(self.modules.values())
            while pending:
                symbol = pending.pop()
                if id(symbol) in seen:
                    continue
                seen.add(id(symbol))
                index.setdefault(symbol.codegen_name, symbol)
                if isinstance(symbol, ModuleSymbol):
                    pending.extend(symbol.members.values())
                    pending.extend(symbol.codegen_symbols.values())
            self._module_symbol_index = len(self.modules), index
        return index

    def _type_symbol(self: Any, base: Any) -> Any:
        """Return the declaration of a type, or None for a type without one."""
        return self._type_named(base.name)

    def _type_named(self: Any, name: str) -> Any:
        """Return the declaration of the type with this name, also where a variable or a function hides the name."""
        symbol = self.current_scope.lookup(name)
        if isinstance(symbol, VariableSymbol) or isinstance(symbol, FunctionSymbol) and not symbol.is_builtin:
            symbol = self.current_scope.lookup_type(name)
        return symbol or self._lookup_symbol_by_codegen_name(name)
