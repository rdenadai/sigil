"""Which values can be the same object, for the check that a pure function changes nothing its caller can see.

A cell stands for one mutable object or more. Two values that can be the same object share a cell, so assigning one
to the other joins their cells for the whole body. This is conservative: it can call a local value read-only, never the
opposite.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, NamedTuple

# Any part of a value. A cell has either this field, or fields with names.
ELEMENT = "*"
# Everything that can be reached from here on. A longer path is cut to this, so paths are finite.
REACHABLE = "**"
# Starts the name of each value that a closure captured. Only a call of the closure reaches it.
CAPTURED = "^"
_LONGEST_PATH = 3

PARAMETER = "parameter"
MODULE = "module"
# A value of unknown origin: from a handler, from code that is not followed, or from around the code in question.
OUTSIDE = "outside"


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


def _everything(path: tuple[str, ...]) -> tuple[str, ...]:
    return path if path[-1:] == (REACHABLE,) else (*path, REACHABLE)


class Cell:
    __slots__ = ("_joined", "constant", "fields", "functions", "opaque", "roots", "whole")
    # Grows whenever two cells join, or a cell gets another function: what was read from cells can be old then.
    changes = 0

    def __init__(self, *roots: Root, functions: tuple[Any, ...] = (), opaque: bool = False) -> None:
        self._joined: Cell | None = None
        self.fields: dict[str, Cell] = {}
        self.roots = set(roots)
        # The functions that the value can be; `opaque` says that there can be others.
        self.functions = {id(function): function for function in functions}
        self.opaque = opaque
        # The name of a function or a lambda: a value that nothing can change, so it never shares its cell.
        self.constant = False
        # The cell stands for everything that can be reached from it, too. Every root of such a cell says so.
        self.whole = any(root.path[-1:] == (REACHABLE,) for root in roots)

    @classmethod
    def of_function(cls, function: Any) -> Cell:
        cell = cls(functions=(function,))
        cell.constant = True
        return cell

    def stored(self) -> Cell:
        """The cell of a variable that this value initializes."""
        return Cell(functions=tuple(self.functions.values())) if self.constant else self

    @property
    def is_exposed(self) -> bool:
        """Whether code that is not followed can have given this value, or put something in it."""
        cell = self.find()
        return cell.opaque or any(root.kind != MODULE for root in cell.roots)

    @property
    def is_open(self) -> bool:
        """Whether the value can be a function that is not in `functions`."""
        return self.is_exposed or not self.find().functions

    def find(self) -> Cell:
        cell = self
        while cell._joined is not None:
            cell = cell._joined
        while self._joined is not None:
            self._joined, self = cell, self._joined
        return cell

    def field(self, name: str) -> Cell:
        cell = self.find()
        if cell.whole or cell.constant:
            return cell
        if name == ELEMENT and name not in cell.fields and cell.fields:
            # Any part from now on: the parts with names are some of them.
            cell.fields[ELEMENT] = Cell(*(root.part(name) for root in cell.roots), opaque=cell.opaque)
            cell.unify_parts()
            cell = cell.find()
        known = cell.fields.get(name) or cell.fields.get(ELEMENT)
        if known is None:
            known = cell.fields[name] = Cell(*(root.part(name) for root in cell.roots), opaque=cell.opaque)
        return known.find()

    def unify_parts(self) -> None:
        """Keep only one part, when some name of a part is not known."""
        parts, self.fields = self.fields, {ELEMENT: self.fields[ELEMENT]}
        for part in parts.values():
            join(self.find().fields.get(ELEMENT, self), part)

    def walk(self, path: tuple[str, ...]) -> Cell:
        cell = self.find()
        for name in path:
            if name == REACHABLE:
                return cell.collapse()
            cell = cell.field(name)
        return cell

    def collapse(self) -> Cell:
        """Make the cell stand for everything that can be reached from it."""
        cell = self.find()
        if cell.constant or cell.whole:
            return cell
        for part in cell.make_whole():
            for inner in list(part.reachable()):
                join(cell, inner)
        return cell.find()

    def make_whole(self) -> list[Cell]:
        """Give up the parts of the cell, which the caller joins with it."""
        self.whole = True
        self.roots = {root._replace(path=_everything(root.path)) for root in self.roots}
        parts, self.fields = list(self.fields.values()), {}
        return parts

    def parts(self, path: tuple[str, ...]) -> Iterator[Cell]:
        """Yield the cells that a write to a path can change."""
        if path[-1:] == (REACHABLE,):
            yield from self.walk(path[:-1]).reachable()
        else:
            yield self.walk(path)

    def reachable(self, *, captured: bool = True) -> Iterator[Cell]:
        seen: set[int] = set()
        pending = [self]
        while pending:
            cell = pending.pop().find()
            if id(cell) not in seen:
                seen.add(id(cell))
                pending.extend(part for name, part in cell.fields.items() if captured or name[0] != CAPTURED)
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
        target = first.find()
        if not second.functions.keys() <= target.functions.keys():
            Cell.changes += 1
            target.functions |= second.functions
        return target
    pending = [(first, second)]
    while pending:
        left, right = (cell.find() for cell in pending.pop())
        if left is right:
            continue
        if left.whole or right.whole:
            for side in (left, right):
                pending.extend((side, part) for part in side.make_whole())
        elif ELEMENT in left.fields or ELEMENT in right.fields:
            for side in (left, right):
                if side.fields:
                    side.field(ELEMENT)
            left, right = left.find(), right.find()
        for name in {*left.fields, *right.fields}:
            # A part that only one side has moves over as it is, unless the other side is an object from outside,
            # whose parts are known by their roots.
            if (name in left.fields or left.roots) and (name in right.fields or right.roots):
                pending.append((left.field(name), right.field(name)))
        left, right = left.find(), right.find()
        if left is right:
            continue
        Cell.changes += 1
        right._joined = left
        left.fields = {**right.fields, **left.fields}
        left.roots |= right.roots
        left.functions |= right.functions
        left.opaque = left.opaque or right.opaque
        left.whole = left.whole or right.whole
    return first.find()


__all__ = ["CAPTURED", "ELEMENT", "MODULE", "OUTSIDE", "PARAMETER", "REACHABLE", "Cell", "Root", "join"]
