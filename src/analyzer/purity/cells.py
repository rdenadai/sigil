"""Which values can be the same object, for the check that a pure function changes nothing its caller can see.

A cell stands for one mutable object or more. Two values that can be the same object share a cell, so assigning one
to the other joins their cells for the whole body. This is conservative: it can call a local value read-only, never the
opposite.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, NamedTuple

ELEMENT = "*"
# Everything that can be reached from here on. A longer path is cut to this, so paths are finite.
REACHABLE = "**"
_LONGEST_PATH = 3


class Root(NamedTuple):
    """An object that exists outside of a body: a part of a parameter, a module variable, or a value of unknown origin."""

    kind: str
    owner: Any
    path: tuple[str, ...] = ()

    def part(self, name: str) -> Root:
        if self.path[-1:] == (REACHABLE,):
            return self
        name = name if len(self.path) + 1 < _LONGEST_PATH else REACHABLE
        return self._replace(path=(*self.path, name))


class Cell:
    __slots__ = ("_joined", "constant", "fields", "functions", "opaque", "roots")

    def __init__(self, *roots: Root, functions: tuple[Any, ...] = (), opaque: bool = False) -> None:
        self._joined: Cell | None = None
        self.fields: dict[str, Cell] = {}
        self.roots = set(roots)
        # The functions that the value can be; `opaque` says that there can be others.
        self.functions = {id(function): function for function in functions}
        self.opaque = opaque
        # The name of a function or a lambda: a value that nothing can change, so it never shares its cell.
        self.constant = False

    @classmethod
    def of_function(cls, function: Any) -> Cell:
        cell = cls(functions=(function,))
        cell.constant = True
        return cell

    def stored(self) -> Cell:
        """The cell of a variable that this value initializes."""
        return Cell(functions=tuple(self.functions.values())) if self.constant else self

    def find(self) -> Cell:
        cell = self
        while cell._joined is not None:
            cell = cell._joined
        while self._joined is not None:
            self._joined, self = cell, self._joined
        return cell

    def field(self, name: str) -> Cell:
        cell = self.find()
        known = cell.fields.get(name) or (cell.fields.get(ELEMENT) if not cell.roots else None)
        if known is not None:
            return known.find()
        if cell.roots and all(root.path[-1:] == (REACHABLE,) for root in cell.roots):
            return cell
        known = Cell(*(root.part(name) for root in cell.roots), opaque=cell.opaque)
        cell.fields[name] = known
        return known

    def walk(self, path: tuple[str, ...]) -> Cell:
        cell = self.find()
        for name in path:
            if name == REACHABLE:
                for part in list(cell.reachable()):
                    join(cell, part)
                return cell.find()
            cell = cell.field(name)
        return cell

    def parts(self, path: tuple[str, ...]) -> Iterator[Cell]:
        """Yield the cells that a write to a path can change."""
        if path[-1:] == (REACHABLE,):
            yield from self.walk(path[:-1]).reachable()
        else:
            yield self.walk(path)

    def reachable(self) -> Iterator[Cell]:
        seen: set[int] = set()
        pending = [self]
        while pending:
            cell = pending.pop().find()
            if id(cell) not in seen:
                seen.add(id(cell))
                pending.extend(cell.fields.values())
                yield cell


def join(first: Cell | None, second: Cell | None) -> Cell | None:
    """Make two values share a cell. None is a value that cannot change, such as a number."""
    if first is None or second is None:
        return first or second
    if first.constant or second.constant:
        if first.constant and second.constant:
            first, second = first.stored(), second
        elif first.constant:
            first, second = second, first
        first.find().functions |= second.functions
        return first.find()
    pending = [(first, second)]
    while pending:
        left, right = (cell.find() for cell in pending.pop())
        if left is right:
            continue
        for name in {*left.fields, *right.fields}:
            # A part that only one side has moves over as it is, unless the other side is an object from outside,
            # whose parts are known by their roots.
            if (name in left.fields or left.roots) and (name in right.fields or right.roots):
                pending.append((left.field(name), right.field(name)))
        left, right = left.find(), right.find()
        right._joined = left
        left.fields = {**right.fields, **left.fields}
        left.roots |= right.roots
        left.functions |= right.functions
        left.opaque = left.opaque or right.opaque
    return first.find()


__all__ = ["ELEMENT", "REACHABLE", "Cell", "Root", "join"]
