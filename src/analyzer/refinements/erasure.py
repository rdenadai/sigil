"""Give the refined types of a program the names of their base types, once the analysis has used the difference.

A type is equal to another one by its name, and `list[Port]` has the name of its element. So every type that holds a
refined type gets the name that it has with the base type, and every table that has it as a key puts it in again.
"""

from __future__ import annotations

from dataclasses import fields
from functools import cache
from typing import Any

from src.analyzer.refinements.types import erase
from src.analyzer.symbols import RefinementSymbol
from src.analyzer.type_parts import direct_parts
from src.analyzer.types import SemanticType, substitute_type

_PLAIN = {str, int, bool, float, bytes, type(None)}


@cache
def _slots(kind: type) -> tuple[str, ...]:
    """The slots of a class, with those of its base classes."""
    found: list[str] = []
    for owner in kind.__mro__:
        names = getattr(owner, "__slots__", ())
        found += (names,) if isinstance(names, str) else names
    return tuple(found)


def _parts(item: Any) -> list[Any]:
    kind: Any = type(item)
    found: list[Any] = []
    # The result of an analysis is a dictionary with attributes.
    if isinstance(item, dict):
        found += [*item.keys(), *item.values()]
    elif kind in {list, tuple, set, frozenset}:
        found += item
    if kind.__module__.startswith("src."):
        found += getattr(item, "__dict__", {}).values()
        found += [getattr(item, name, None) for name in _slots(kind)]
    return found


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
    refined: dict[int, bool] = {}

    def holds_refinement(kind: SemanticType) -> bool:
        # The types of a program share their parts, so each of them is read once.
        if (known := refined.get(id(kind))) is None:
            known = refined[id(kind)] = kind.wide is not None or any(map(holds_refinement, direct_parts(kind)))
        return known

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
