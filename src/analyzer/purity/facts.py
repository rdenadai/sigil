"""What a function does besides returning a value, and the reason that explains each fact."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from src.analyzer.purity.cells import REACHABLE, Cell, Root
from src.analyzer.symbols import FunctionSymbol
from src.analyzer.types import FunctionType
from src.parser.schema import ASTNode

# A kind, then what identifies the fact: a variable, a part of a parameter, or a type parameter and its method.
Fact = tuple[Any, ...]
# The names that lead from a value to a part of it. REACHABLE at the end stands for all that is further away.
Path = tuple[str, ...]
_LONGEST_RESULT = 3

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
# An effect that the program declares, which no handler around the statement takes.
EFFECT = "effect"
# A part of a parameter, or a module variable, reaches code that is not followed and can change it there or later. The
# code has facts of its own, so these only say which variables of the module can change. A leak through a type
# parameter also names it and the method, because the type argument can decide it.
LEAK = "leak"
ESCAPE = "escape"
# Which fact of one statement explains it best, first.
_ORDER = (BLOCKING, CONSOLE, EXTERNAL, EFFECT, UNKNOWN, GLOBAL_WRITE, PARAMETER_WRITE, CAPTURE_WRITE, HANDLER_WRITE)
NOT_EFFECTS = frozenset({LEAK, ESCAPE})


@dataclass(frozen=True, slots=True)
class Cause:
    """The statement of a body that makes a fact true, and the fact of the callee when it is a call."""

    node: ASTNode
    home: Any
    text: str
    callee: Any = None
    fact: Fact = ()
    # How to make the statement pure, when it says more than to remove it.
    help: str | None = None


@dataclass(slots=True)
class Facts:
    found: dict[Fact, Cause] = field(default_factory=dict)
    # The other statements that make a fact true. In a recursion, the first one can lead back to itself.
    more: dict[Fact, list[Cause]] = field(default_factory=dict)
    # Pairs of roots that the function can make the same object.
    links: frozenset[tuple[Root, Root]] = frozenset()
    # Where the result holds an object from outside of the function.
    result: frozenset[tuple[Path, Root]] = frozenset()
    # Pairs of places in the result that can hold the same object.
    shared: frozenset[tuple[Path, Path]] = frozenset()
    # Parts of the parameters where the function can store a function value.
    stores: frozenset[Root] = frozenset()
    # Module variables that can hold the same object.
    aliases: frozenset[tuple[int, int]] = frozenset()

    def record(self, fact: Fact, cause: Cause) -> None:
        causes = [self.found.setdefault(fact, cause), *self.more.get(fact, ())]
        if all(other.node is not cause.node or other.callee is not cause.callee for other in causes):
            self.more.setdefault(fact, []).append(cause)

    def causes(self, fact: Fact) -> list[Cause]:
        return [self.found[fact], *self.more.get(fact, ())] if fact in self.found else []

    def promised(self, name: str) -> Facts:
        """What a caller must still check of a function that is declared pure: the types that it is given.

        A pure constructor also writes its object, whose fields can hold objects that others have.
        """
        kept = {(PROMISE, *fact[1:]): cause for fact, cause in self.found.items() if fact[0] in {BOUND_CALL, PROMISE}}
        kept |= {fact: cause for fact, cause in self.found.items() if fact[0] == LEAK and len(fact) == 3}
        if name == "new":
            kept |= {fact: cause for fact, cause in self.found.items() if fact[:2] == (PARAMETER_WRITE, "self")}
        return replace(self, found=kept, more={})

    def grown(self, new: Facts) -> bool:
        return not (
            new.found.keys() <= self.found.keys()
            and new.links <= self.links
            and new.result <= self.result
            and new.shared <= self.shared
            and new.stores <= self.stores
            and new.aliases <= self.aliases
        )

    def merged(self, new: Facts) -> Facts:
        # The last scan knows the most, so its causes do not depend on the order of the scans.
        return Facts(
            {**self.found, **new.found},
            {**self.more, **new.more},
            self.links | new.links,
            self.result | new.result,
            self.shared | new.shared,
            self.stores | new.stores,
            self.aliases | new.aliases,
        )


def rank(fact: Fact, cause: Cause) -> tuple[Any, ...]:
    """Order facts by their statements in the source."""
    token = cause.node.token
    place = (token.line, token.column) if token is not None else (0, 0)
    return (*place, _ORDER.index(fact[0]) if fact[0] in _ORDER else len(_ORDER))


def signature_of(symbol: FunctionSymbol) -> FunctionType:
    assert isinstance(symbol.type, FunctionType)
    return symbol.type


def result_structure(cell: Cell, roots_of: Any) -> tuple[frozenset[tuple[Path, Root]], frozenset[tuple[Path, Path]]]:
    """Describe the outside objects in a value, and the places in it that hold the same object.

    A caller builds a value of its own from this, so each object must be found by every path that leads to it.
    """
    start = cell.find()
    found: set[tuple[Path, Root]] = {((), root) for root in roots_of(start)}
    paths: dict[int, list[Path]] = {id(start): [()]}
    holders: dict[int, set[tuple[int, str]]] = {}
    pending: list[tuple[Path, Cell]] = [((), start)]
    while pending:
        path, part = pending.pop()
        for name, child in part.fields.items():
            child = child.find()
            inner = path
            if path[-1:] != (REACHABLE,):
                inner = (*path, name if len(path) < _LONGEST_RESULT else REACHABLE)
            holders.setdefault(id(child), set()).add((id(part), name))
            # The caller finds a part of an outside object from the object.
            known = {root.part(name) for root in roots_of(part)}
            found.update((inner, root) for root in roots_of(child) if root not in known)
            if inner not in (places := paths.setdefault(id(child), [])):
                places.append(inner)
                pending.append((inner, child))
    shared: set[tuple[Path, Path]] = set()
    for key, places in paths.items():
        first, *others = sorted(places)
        shared.update((first, other) for other in others)
        if len(holders.get(key, ())) > 1:
            # Two ways to the object can have the same path when the path is cut.
            shared.update((path, path) for path in places if path[-1:] == (REACHABLE,))
    return frozenset(found), frozenset(shared)


__all__ = [
    "BLOCKING",
    "BOUND_CALL",
    "CAPTURE_WRITE",
    "CONSOLE",
    "EFFECT",
    "ESCAPE",
    "EXTERNAL",
    "GLOBAL_WRITE",
    "HANDLER_WRITE",
    "LEAK",
    "MODULE_READ",
    "NOT_EFFECTS",
    "PARAMETER_WRITE",
    "PROMISE",
    "UNKNOWN",
    "Cause",
    "Fact",
    "Facts",
    "Path",
    "rank",
    "result_structure",
    "signature_of",
]
