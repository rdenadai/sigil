"""What a function does besides returning a value, and the reason that explains each fact."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.analyzer.purity.cells import ELEMENT, Cell, Root
from src.analyzer.symbols import FunctionSymbol
from src.analyzer.types import FunctionType
from src.parser.schema import ASTNode

# A kind, then what identifies the fact: a variable, a part of a parameter, or a type parameter and its method.
Fact = tuple[Any, ...]

BLOCKING = "Blocking"
CONSOLE = "Console"
EXTERNAL = "External"
GLOBAL_WRITE = "GlobalWrite"
# The callee is only known by a type that does not promise anything.
UNKNOWN = "unknown"
PARAMETER_WRITE = "parameter"
CAPTURE_WRITE = "capture"
# A value that a handler gave, or a parameter of a handler clause, changed.
HANDLER_WRITE = "handler"
MODULE_READ = "read"
# A call through a type parameter: the type argument decides.
BOUND_CALL = "bound"
# The same, in a function that is declared pure, so the type argument must keep the promise.
PROMISE = "promise"


@dataclass(frozen=True, slots=True)
class Cause:
    """The statement of a body that makes a fact true, and the fact of the callee when it is a call."""

    node: ASTNode
    home: Any
    text: str
    callee: Any = None
    fact: Fact = ()


@dataclass(slots=True)
class Facts:
    found: dict[Fact, Cause] = field(default_factory=dict)
    # Pairs of roots that the function can make the same object.
    links: frozenset[tuple[Root, Root]] = frozenset()
    # Where the result holds an object from outside of the function.
    result: frozenset[tuple[tuple[str, ...], Root]] = frozenset()

    def promised(self) -> Facts:
        """What a caller must still check of a function that is declared pure: the types that it is given."""
        kept = {(PROMISE, *fact[1:]): cause for fact, cause in self.found.items() if fact[0] in {BOUND_CALL, PROMISE}}
        return Facts(kept, self.links, self.result)

    def grown(self, new: Facts) -> bool:
        return not (new.found.keys() <= self.found.keys() and new.links <= self.links and new.result <= self.result)

    def merged(self, new: Facts) -> Facts:
        # The first cause of a fact stays: it was found in a callee before it was found here, so no chain has a cycle.
        return Facts({**new.found, **self.found}, self.links | new.links, self.result | new.result)


def signature_of(symbol: FunctionSymbol) -> FunctionType:
    assert isinstance(symbol.type, FunctionType)
    return symbol.type


def outside_parts(cell: Cell | None, keep: Any) -> frozenset[tuple[tuple[str, ...], Root]]:
    """Describe the roots in a value, by the path that leads to them."""
    found: set[tuple[tuple[str, ...], Root]] = set()
    seen: set[int] = set()
    pending: list[tuple[tuple[str, ...], Cell]] = [((), cell)] if cell is not None else []
    while pending:
        path, part = pending.pop()
        part = part.find()
        if id(part) in seen:
            continue
        seen.add(id(part))
        found.update((path, root) for root in map(keep, part.roots) if root is not None)
        # Deeper levels share the last one: the path only has to be long enough to tell a value from its parts.
        pending.extend((path if len(path) == 2 else (*path, name), child) for name, child in part.fields.items())
    return frozenset(found)


__all__ = [
    "BLOCKING",
    "BOUND_CALL",
    "CAPTURE_WRITE",
    "CONSOLE",
    "ELEMENT",
    "EXTERNAL",
    "GLOBAL_WRITE",
    "HANDLER_WRITE",
    "MODULE_READ",
    "PARAMETER_WRITE",
    "PROMISE",
    "UNKNOWN",
    "Cause",
    "Fact",
    "Facts",
    "outside_parts",
    "signature_of",
]
