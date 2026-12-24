"""The methods of the core protocols that a class declares, as the analyzer and code generation read them."""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from src.analyzer.symbols import ClassSymbol, FunctionSymbol
from src.specialization.base_fields import class_owners


def find_method(symbol: ClassSymbol, name: str) -> FunctionSymbol | None:
    return next((owner.methods[name] for owner in class_owners(symbol) if name in owner.methods), None)


def core_methods(symbols: Iterable[object]) -> set[str]:
    """Return the names of the core methods that the operations on objects of some classes run."""
    return {name for symbol in symbols if isinstance(symbol, ClassSymbol) for name in _methods_of(symbol)}


def _methods_of(symbol: ClassSymbol) -> Iterator[str]:
    if find_method(symbol, "to_string") is not None:
        yield "to_string"
