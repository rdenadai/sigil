"""Which values can be the same object, for the check that a pure function changes nothing its caller can see.

A cell stands for one mutable object or more. Two values that can be the same object share a cell, so assigning one
to the other joins their cells for the whole body. This is conservative: it can call a local value read-only, never the
opposite.

What is not told apart is never forgotten: it collapses into one cell that stands for all of it. A change of any part
is then a change of every part, and what is stored in one part can be found in all of them. That is what happens to a
path that is too long, to a value that has too many names, and to a value that is only known as a part of another.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, NamedTuple

# Any part of a value. A cell has either this field, or fields with names.
ELEMENT = "*"
# At the end of a path: everything below the value that the rest of the path names, as one cell.
REACHABLE = "**"
# Starts the name of each value that a closure captured. Only a call of the closure reaches it.
CAPTURED = "^"
# A longer path is cut, and so is one that comes back to a field, as in a tree. So paths are finite.
_LONGEST_PATH = 6
# An object with more names than this, such as a node of a graph that a loop walks, collapses.
_MOST_ROOTS = 12

PARAMETER = "parameter"
MODULE = "module"
# A value of unknown origin: from a handler, from code that is not followed, or from around the code in question.
OUTSIDE = "outside"


def extended(path: tuple[str, ...], name: str) -> tuple[str, ...]:
    """The path of a part of a value."""
    if path[-1:] == (REACHABLE,):
        return path
    if len(path) >= _LONGEST_PATH or name != ELEMENT and name in path:
        name = REACHABLE
    return (*path, name)


class Root(NamedTuple):
    """An object that exists outside of a body: a part of a parameter, a module variable, or a value of unknown origin."""

    kind: str
    owner: Any
    path: tuple[str, ...] = ()

    def part(self, name: str) -> Root:
        return self._replace(path=extended(self.path, name))

    def above(self) -> Root:
        """The object whose parts a cut path names."""
        return self._replace(path=self.path[:-1])

    def below(self) -> Root:
        return self if self.path[-1:] == (REACHABLE,) else self._replace(path=(*self.path, REACHABLE))


def _with_everything(roots: set[Root]) -> set[Root]:
    """The names of some objects and of all that is below them, without those that another name includes."""
    below = {root.below() for root in roots}

    def is_included(root: Root) -> bool:
        last = len(root.path) - (root.path[-1:] == (REACHABLE,))
        return any(root._replace(path=(*root.path[:end], REACHABLE)) in below for end in range(last))

    return {root for root in roots | below if not is_included(root)}


class Cell:
    __slots__ = ("_joined", "constant", "fields", "folded", "fresh", "functions", "lent", "opaque", "roots", "whole")
    # Grows with every change of the cells of a body: what was read from them can be old then.
    changes = 0

    def __init__(self, *roots: Root, functions: tuple[Any, ...] = (), opaque: bool = False) -> None:
        self._joined: Cell | None = None
        self.fields: dict[str, Cell] = {}
        self.roots = set(roots)
        # The functions that the value can be; `opaque` says that there can be others.
        self.functions = {id(function): function for function in functions}
        self.opaque = opaque
        # The caller has the object that this is a part of, so it can store another value here.
        self.lent = False
        # The step of a body that made every object of the cell, or None. See `BodyScanner.step`.
        self.fresh: object | None = None
        # The object is also one of its own parts, so the names of those parts do not say all that they can be.
        self.folded = False
        # The name of a function or a lambda: a value that nothing can change, so it never shares its cell.
        self.constant = False
        # The cell stands for everything that can be reached from it, too. Every root of such a cell says so.
        self.whole = any(root.path[-1:] == (REACHABLE,) for root in roots)
        if self.whole:
            self.roots = _with_everything(self.roots)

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
            part = cell.fields[ELEMENT] = Cell(*(root.part(name) for root in cell.roots), opaque=cell.opaque)
            part.fresh = cell.fresh
            cell.unify_parts()
            cell = cell.find()
        known = cell.fields.get(name) or cell.fields.get(ELEMENT)
        if known is None:
            Cell.changes += 1
            known = cell.fields[name] = Cell(*(root.part(name) for root in cell.roots), opaque=cell.opaque)
            known.fresh = cell.fresh
        return known.find()

    def unify_parts(self) -> None:
        """Keep only one part, when some name of a part is not known."""
        parts, self.fields = self.fields, {ELEMENT: self.fields[ELEMENT]}
        for part in parts.values():
            join(self.find().fields.get(ELEMENT, self), part)

    def folds(self, other: Cell, name: str) -> bool:
        """Whether two parts of one outside object become one, and only one of them has this part so far.

        In a tree, a walk down makes a node and its child one cell. The parts would get names until the names are cut,
        and then all of them would collapse. The link between the two parts says as much.
        """
        missing = next((side for side in (self, other) if name not in side.fields), None)
        return (
            missing is not None
            and len({(root.kind, root.owner) for root in (*self.roots, *other.roots)}) == 1
            and any(root.part(name).path[-1:] == (REACHABLE,) for root in missing.roots)
        )

    def walk(self, path: tuple[str, ...]) -> Cell:
        cell = self.find()
        for name in path:
            cell = cell.everything_below() if name == REACHABLE else cell.field(name)
        return cell

    def everything_below(self) -> Cell:
        """One cell for all the parts of this one, and all their parts."""
        cell = self.find()
        below = cell.field(ELEMENT).collapse()
        if not below.constant:
            below.roots = _with_everything(below.roots | {root.below() for root in cell.roots})
        return below

    def collapse(self) -> Cell:
        """Make the cell stand for everything that can be reached from it."""
        cell = self.find()
        if cell.constant or cell.whole:
            return cell
        for part in cell.make_whole():
            join(cell, part)
        return cell.find()

    def make_whole(self) -> list[Cell]:
        """Give up the parts of the cell, which the caller joins with it."""
        Cell.changes += 1
        self.whole = True
        self.roots = _with_everything(self.roots)
        parts, self.fields = list(self.fields.values()), {}
        return parts

    def visible_parts(self) -> list[Cell]:
        """The parts that code with the value can name, and not what a closure captured."""
        return [part for name, part in self.find().fields.items() if name[0] != CAPTURED]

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
        for name in dict.fromkeys((*left.fields, *right.fields)):
            # A part that only one side has moves over as it is, unless the other side is an object from outside,
            # whose parts are known by their roots.
            if all(name in side.fields or side.roots for side in (left, right)):
                if left.folds(right, name):
                    left.folded = True
                else:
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
        left.lent = left.lent or right.lent
        left.folded = left.folded or right.folded
        left.fresh = left.fresh if left.fresh is right.fresh else None
        left.whole = left.whole or right.whole
        if left.whole:
            left.roots = _with_everything(left.roots)
        elif len(left.roots) > _MOST_ROOTS:
            pending.extend((left, part) for part in left.make_whole())
    return first.find()


__all__ = ["CAPTURED", "ELEMENT", "MODULE", "OUTSIDE", "PARAMETER", "REACHABLE", "Cell", "Root", "extended", "join"]
