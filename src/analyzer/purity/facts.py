"""What a function does besides returning a value, and the reason that explains each fact."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from typing import Any

from src.analyzer.purity.cells import REACHABLE, Cell, Root, extended
from src.analyzer.symbols import FunctionSymbol
from src.analyzer.types import FunctionType
from src.parser.schema import ASTNode

# A kind, then what identifies the fact: a variable, a part of a parameter, or a type parameter and its method.
Fact = tuple[Any, ...]
# The names that lead from a value to a part of it. REACHABLE at the end stands for all that is further away.
Path = tuple[str, ...]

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
# Code of the function changes a part of its result after it returned: a generator goes on, or a task runs. The result is
# a new object, so this is no effect. But a caller that stores something in the result finds it changed.
RESULT_WRITE = "result"
# The same for a part of a parameter. When the function also changes it before, there is a PARAMETER_WRITE, too.
LATE_WRITE = "late"
# What a function with `@finishes` does to the value that it ends.
FINISHES_IT = "finishes it"

# Which fact of one statement explains it best, first.
_ORDER = (BLOCKING, CONSOLE, EXTERNAL, EFFECT, UNKNOWN, GLOBAL_WRITE, PARAMETER_WRITE, CAPTURE_WRITE, HANDLER_WRITE)
NOT_EFFECTS = frozenset({LEAK, ESCAPE, RESULT_WRITE, LATE_WRITE})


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
    # The next ones are sets with an order, so that no result depends on the hash of a name.
    # Pairs of roots that the function can make the same object.
    links: dict[tuple[Root, Root], None] = field(default_factory=dict)
    # Where the result holds an object from outside of the function.
    result: dict[tuple[Path, Root], None] = field(default_factory=dict)
    # Pairs of places in the result that can hold the same object.
    shared: dict[tuple[Path, Path], None] = field(default_factory=dict)
    # Parts of the parameters where the function can store a function value.
    stores: dict[Root, None] = field(default_factory=dict)
    # Module variables that can hold the same object.
    aliases: dict[tuple[int, int], None] = field(default_factory=dict)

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
        kept |= {
            fact: cause
            for fact, cause in self.found.items()
            if fact[0] == RESULT_WRITE
            or fact[0] == LEAK
            and len(fact) == 3
            or name == "new"
            and fact[0] in {PARAMETER_WRITE, LATE_WRITE}
            and fact[1] == "self"
        }
        return replace(self, found=kept, more={})

    def grown(self, new: Facts) -> bool:
        return not (
            new.found.keys() <= self.found.keys()
            and new.links.keys() <= self.links.keys()
            and new.result.keys() <= self.result.keys()
            and new.shared.keys() <= self.shared.keys()
            and new.stores.keys() <= self.stores.keys()
            and new.aliases.keys() <= self.aliases.keys()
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


def ordered(items: Iterable[Any]) -> dict[Any, None]:
    return dict.fromkeys(sorted(set(items), key=repr))


def places(start: Cell) -> dict[int, tuple[Cell, dict[Path, None]]]:
    """Every path that leads to each cell of a value."""
    start = start.find()
    found: dict[int, tuple[Cell, dict[Path, None]]] = {id(start): (start, {(): None})}
    pending: list[tuple[Path, Cell]] = [((), start)]
    while pending:
        path, part = pending.pop()
        for name, child in part.fields.items():
            child, inner = child.find(), extended(path, name)
            known = found.setdefault(id(child), (child, {}))[1]
            if inner not in known:
                known[inner] = None
                pending.append((inner, child))
    return found


def result_structure(
    start: Cell, roots_of: Callable[[Cell], Iterable[Root]]
) -> tuple[set[tuple[Path, Root]], set[tuple[Path, Path]]]:
    """Describe the outside objects in a value, and the places in it that hold the same object.

    A caller builds a value of its own from this, so each object must be found by every path that leads to it. A path
    that is cut names one place for all that is below it, whatever is there.
    """
    found: set[tuple[Path, Root]] = set()
    shared: set[tuple[Path, Path]] = set()
    parts = places(start)
    # The caller finds a part of an outside object from the object.
    known: dict[int, set[Root]] = {}
    for part, _ in parts.values():
        for name, child in part.fields.items():
            known.setdefault(id(child.find()), set()).update(root.part(name) for root in roots_of(part))
    for key, (part, paths) in parts.items():
        first, *others = sorted(paths)
        found.update((first, root) for root in roots_of(part) if root not in known.get(key, ()))
        shared.update((first, other) for other in others)
        if part.whole:
            below = first if first[-1:] == (REACHABLE,) else (*first, REACHABLE)
            shared.add((first, below))
        shared.update((path, path) for path in paths if path[-1:] == (REACHABLE,))
    return found, shared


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
    "LATE_WRITE",
    "LEAK",
    "MODULE_READ",
    "NOT_EFFECTS",
    "PARAMETER_WRITE",
    "PROMISE",
    "RESULT_WRITE",
    "UNKNOWN",
    "Cause",
    "Fact",
    "Facts",
    "Path",
    "ordered",
    "places",
    "rank",
    "result_structure",
    "signature_of",
]
