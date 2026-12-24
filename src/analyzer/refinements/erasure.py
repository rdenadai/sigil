"""Give the refined types of a program the names of their base types, once the analysis has used the difference.

A type is equal to another one by its name, and `list[Port]` has the name of its element. So every type that holds a
refined type gets the name that it has with the base type, and every table that has it as a key puts it in again.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import fields
from typing import Any

from src.analyzer.refinements.types import erase
from src.analyzer.symbols import RefinementSymbol
from src.analyzer.type_parts import holds_refinement
from src.analyzer.types import SemanticType, substitute_type

_PLAIN = {str, int, bool, float, bytes, type(None)}


def _parts(item: Any) -> Iterator[Any]:
    kind = type(item)
    # The result of an analysis is a dictionary with attributes.
    if isinstance(item, dict):
        yield from item.keys()
        yield from item.values()
    elif kind in {list, tuple, set, frozenset}:
        yield from item
    if kind.__module__.startswith("src."):
        yield from getattr(item, "__dict__", {}).values()
        for owner in kind.__mro__:
            names = getattr(owner, "__slots__", ())
            yield from (getattr(item, name, None) for name in ((names,) if isinstance(names, str) else names))


def erase_refinements(analyses: dict[str, Any]) -> None:
    symbols = [
        symbol
        for analysis in analyses.values()
        for symbol in analysis["symbols"].values()
        if isinstance(symbol, RefinementSymbol)
    ]
    if not symbols:
        return
    pending: list[Any] = [analyses]
    seen: dict[int, Any] = {}
    kinds: list[SemanticType] = []
    tables: list[dict[Any, Any] | set[Any]] = []
    while pending:
        item = pending.pop()
        if type(item) in _PLAIN or id(item) in seen:
            continue
        seen[id(item)] = item
        if isinstance(item, SemanticType) and item.wide is None and holds_refinement(item):
            kinds.append(item)
        elif isinstance(item, (dict, set)) and any(type(key) not in _PLAIN for key in item):
            tables.append(item)
        pending.extend(_parts(item))
    for symbol in symbols:
        erase(symbol.type)
    for kind in kinds:
        renamed = substitute_type(kind, {})
        for field in fields(kind):
            object.__setattr__(kind, field.name, getattr(renamed, field.name))
    for table in tables:
        entries = table.copy()
        table.clear()
        table.update(entries)


__all__ = ["erase_refinements"]
