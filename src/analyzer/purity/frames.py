"""The functions of a body, and what each one does once the whole body is read."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Any

from src.analyzer.purity.cells import ELEMENT, MODULE, OUTSIDE, PARAMETER, REACHABLE, Cell, Root, join
from src.analyzer.purity.facts import (
    CAPTURE_WRITE,
    ESCAPE,
    GLOBAL_WRITE,
    HANDLER_WRITE,
    LATE_WRITE,
    LEAK,
    PARAMETER_WRITE,
    RESULT_WRITE,
    Cause,
    Fact,
    Facts,
    ordered,
    places,
    result_structure,
)
from src.analyzer.types import FunctionType, SemanticType
from src.parser.schema import ASTNode

# With more returned values than this, the caller learns about them as one.
_MOST_RETURNS = 16
_CAPTURE: Fact = (CAPTURE_WRITE,)


@dataclass(eq=False, slots=True)
class Change:
    """A write of a body. What it reaches is only known once the whole body is read."""

    cell: Cell
    cause: Cause
    # It can change every part below the cell, and not the cell itself.
    below: bool = False
    # It can run after the function returned.
    late: bool = False
    # The objects on the way to one that a callee made. The callee can only change something of this body when the
    # body put it there, so the change counts when one of these changed too.
    holders: tuple[Cell, ...] | None = None
    # It can put another value in a part of the cell.
    stores: bool = True
    # It only changes objects that are new at this point, whatever a later statement does with them.
    early: bool = False

    def parts(self) -> list[Cell]:
        cell = self.cell.find()
        if not self.below or cell.whole:
            return [cell]
        return reachable_cells(cell.fields.values())


@dataclass(eq=False, slots=True)
class LocalCall:
    """A call of a local function, whose facts are complete only when the body is."""

    callee: Frame
    arguments: dict[str, Cell | None]
    node: ASTNode
    bindings: dict[str, SemanticType]
    # The callee contains the call, or the closure that makes it.
    recursive: bool = False
    late: bool = False
    applied: set[Any] = field(default_factory=set)
    result: Cell | None = None
    # What `result` and the arguments already have of the callee.
    structure: Facts | None = None


@dataclass(eq=False, slots=True)
class ValueCall:
    """A call of a function value. Later statements can add functions to the value, so it is decided again then."""

    frame: Frame
    value: Cell
    kind: SemanticType | None
    arguments: dict[str, Cell | None]
    node: ASTNode
    name: str
    result: Cell | None
    # A stage that runs when someone reads from the iterator.
    late: bool = False
    seen: set[int | None] = field(default_factory=set)


@dataclass(eq=False, slots=True)
class Specialized:
    """A generic function with its type arguments, as a value."""

    function: Any
    types: tuple[SemanticType, ...]
    # What the methods of the type arguments do.
    given: Facts


class Frame:
    """One function of a body: the function itself, or a local function or lambda inside it."""

    def __init__(self, function: Any = None, kind: Any = None, home: Any = None, node: ASTNode | None = None) -> None:
        self.function = function
        self.name = getattr(function, "name", "")
        self.is_pure = getattr(function, "is_pure", False)
        # What it takes to read the function again, from a body that has no frame for it.
        self.kind = kind if isinstance(kind, FunctionType) else None
        self.home = home
        self.node = node
        self.facts = Facts()
        self.parameters: dict[str, Cell | None] = {}
        # The names of the parameters, and of what the body declares outside of its blocks.
        self.scope: dict[str, Cell | None] = {}
        # The cells that stand for a parameter or a part of one.
        self.rooted: list[Cell] = []
        self.defaults: dict[str, Frame] = {}
        # Each value that the function can return. They stay apart: only one of them is the result of a call.
        self.returns: list[Cell] = []
        # What a generator yields, as an iterator.
        self.yielded: Cell | None = None
        # The result of a call of the function by itself.
        self.again: Cell | None = None
        self.is_async = getattr(function, "is_async", False)
        self.done = False
        self.writes: list[Change] = []
        self.leaks: list[tuple[Cell, tuple[str, ...], Cause]] = []
        self.local_calls: list[LocalCall] = []
        self.captured: list[Cell] = []
        self.captured_writes: dict[tuple[int, bool, bool], Change] = {}
        # How many writes and leaks are facts already.
        self.settled = (0, 0)
        # The cells that a write put something in, and the ones that a write can change after the function returned.
        self.changed: set[int] = set()
        self.late: dict[tuple[int, bool], Cause] = {}
        # Whether the function can put something in an object that exists outside of it. If not, it makes no two parts
        # of its parameters the same object.
        self.reaches_out = False
        # What the scanner knew around the function.
        self.around: Any = None

    @property
    def results(self) -> list[Cell]:
        """The values that a call can give, each one once."""
        found = {id(cell.find()): cell.find() for cell in (*self.returns, self.yielded) if cell is not None}
        cells = list(found.values())
        if len(cells) > _MOST_RETURNS:
            for cell in cells[1:]:
                join(cells[0], cell)
            return [cells[0].find()]
        return cells

    def keep(self, root: Root) -> Root | None:
        """Name a root as a caller of this function knows it, or None for an object of an enclosing function."""
        if root.kind != PARAMETER:
            return root
        frame, name = root.owner
        return root._replace(owner=name) if frame is self else None


class FrameMixin:
    """The end of the scan of a body: writes become facts, once every value that can be the same object has joined."""

    program: Any
    frame: Any
    frames: list[Frame]
    rooted: list[Cell]
    value_calls: list[ValueCall]
    # What each local function does, for the calls that are being joined.
    summaries: dict[int, Facts]

    def finish(self: Any) -> None:
        self.step = object()
        settled = None
        while settled != (settled := (Cell.changes, self.known())):
            self.join_calls()
            self.settle_all()

    def known(self: Any) -> int:
        return sum(len(frame.facts.found) + frame.reaches_out for frame in self.frames)

    def join_calls(self: Any) -> None:
        """Repeat the calls of the body until no more values can be the same object, or the same function.

        A call can find its callee before a later statement completes what the callee is, or what it gives.
        """
        known = -1
        while known != (known := Cell.changes):
            self.summaries = {}
            self.lend()
            while any([self.decide(call) for call in self.value_calls]):
                pass
            calls = [call for frame in self.frames for call in frame.local_calls if not call.recursive]
            for call in calls:
                self.join_call(call)

    def lend(self: Any) -> None:
        """Mark the parts of the objects that the caller has while more of the function can still run."""
        for frame in self.frames if self.has_closures or any(frame.yielded for frame in self.frames) else ():
            objects = [cell.field(ELEMENT) if cell is frame.yielded else cell for cell in frame.results]
            for part in reachable_cells(part for cell in objects for part in cell.find().visible_parts()):
                if not part.lent:
                    part.lent = True
                    Cell.changes += 1

    def join_call(self: Any, call: LocalCall) -> None:
        """Join the values of a call as its callee joins them."""
        callee = call.callee
        structure = self.summaries.get(id(callee))
        if structure is None:
            structure = self.summaries[id(callee)] = self.summary(callee)
        if call.structure is None or call.structure.grown(structure):
            call.structure = structure
            Cell.changes += 1
            self.apply_structure(structure, call.arguments, call.result)
        if callee.captured:
            for cell in callee.results:
                join(call.result, cell)
            for name, cell in self.shared_with_captures(callee):
                join(self.root_cell(name, call.arguments), cell)

    def shared_with_captures(self: Any, callee: Frame) -> list[tuple[Root, Cell]]:
        """The parts of the parameters of a local function that can be objects of the body around it."""
        captured = {id(part) for cell in callee.captured for part in cell.reachable()}
        return [
            (own, cell)
            for cell in reachable_cells(callee.rooted)
            if id(cell) in captured
            for root in cell.roots
            if root.kind == PARAMETER and (own := callee.keep(root)) is not None
        ]

    def settle_all(self: Any) -> None:
        """Turn writes into facts, and follow them from the local functions to their callers."""
        callers: dict[int, list[Frame]] = {}
        for frame in self.frames:
            frame.settled = 0, 0
            frame.changed, frame.late = set(), {}
            for call in frame.local_calls:
                callers.setdefault(id(call.callee), []).append(frame)
        # A closure that gets out of a function can change the parameters of the functions around it.
        size = {id(frame): 0 for frame in self.frames}
        pending = dict.fromkeys(self.frames)
        while pending:
            frame = next(iter(pending))
            del pending[frame]
            self.frame = frame
            for call in frame.local_calls:
                self.apply_local_call(call)
            for changed in (frame, *self.settle(frame)):
                known = len(changed.facts.found) + len(changed.captured_writes)
                if known != size.get(id(changed)):
                    size[id(changed)] = known
                    pending.update(dict.fromkeys(callers.get(id(changed), ())))
                    if changed is not frame:
                        pending[changed] = None

    def apply_local_call(self: Any, call: LocalCall) -> None:
        """Add what a local function is known to do so far, once for each fact."""
        callee = call.callee
        facts = callee.facts.promised(callee.name) if callee.is_pure else callee.facts
        new = {fact: cause for fact, cause in facts.found.items() if fact not in call.applied}
        call.applied.update(new)
        self.late = call.late
        result = callee.again if call.recursive else call.result
        self.apply_effects(Facts(new), callee.function, call.arguments, call.node, call.bindings, callee.name, result)
        for key, change in list(callee.captured_writes.items()) if not callee.is_pure else ():
            if key not in call.applied:
                call.applied.add(key)
                if call.recursive:
                    self.frame.captured.append(change.cell)
                    self.frame.settled = 0, 0
                cause = Cause(self.literal or call.node, self.home, self.calls(callee.name), callee.function, _CAPTURE)
                self.frame.writes.append(replace(change, cause=cause, late=change.late or call.late))
        self.late = False

    def settle(self: Any, frame: Frame) -> list[Frame]:
        """Turn the writes and leaks of a function into facts, and return the other functions that get some."""
        writes, leaks = frame.settled
        frame.settled = len(frame.writes), len(frame.leaks)
        owners: list[Frame] = []
        if frame.writes:
            captured = {id(part) for cell in frame.captured for part in cell.reachable()}
            for change in frame.writes[writes:]:
                if change.holders is None:
                    owners += self.classify(frame, change, captured)
            for change in frame.writes:
                if change.holders is not None:
                    # A cell that stands for everything below it holds its own parts.
                    holds = change.below or change.cell.find().whole
                    reached = (*change.holders, *(change.parts() if holds else ()))
                    counts = any(id(cell.find()) in frame.changed for cell in reached)
                    owners += self.classify(frame, change, captured, None if counts else tuple(reached))
            self.export_late_changes(frame)
        for cell, condition, cause in frame.leaks[leaks:]:
            for part in cell.reachable():
                for root in self.roots_of(part):
                    owners += self.classify_leak(frame, root, condition, cause)
        return owners

    def classify(
        self: Any, frame: Frame, change: Change, captured: set[int], holders: tuple[Cell, ...] | None = None
    ) -> list[Frame]:
        """Record who can see a write. One that only counts when something else changes `holders` is for the callers."""
        counts = holders is None
        late = change.late or frame.yielded is not None
        owners: list[Frame] = []
        parts = [(part, self.roots_of(part)) for part in change.parts()]
        for part, _ in parts:
            if counts and change.stores and change.holders is None:
                frame.changed.add(id(part))
            if late:
                frame.late.setdefault((id(part), False), change.cause)
            if id(part) in captured:
                if counts:
                    frame.facts.record(_CAPTURE, change.cause)
                later = late or frame.is_async
                frame.captured_writes[id(part), later, counts] = replace(
                    change, cell=part, below=False, late=later, holders=holders
                )
        if change.early and frame.yielded is None:
            return owners
        roots = {root for _, found in parts for root in found}
        if change.below:
            # The parts that this body never names.
            whole = change.cell.find()
            roots |= {root.below() for root in whole.roots}
            if late:
                frame.late.setdefault((id(whole), True), change.cause)
        for root in sorted(roots, key=repr) if len(roots) > 1 else roots:
            owners += self.classify_root(frame, root, change, counts=counts, late=late)
        return owners

    def classify_root(self: Any, frame: Frame, root: Root, change: Change, *, counts: bool, late: bool) -> list[Frame]:
        cause, record = change.cause, frame.facts.record
        frame.reaches_out = frame.reaches_out or counts
        own = frame.keep(root)
        if root.kind == PARAMETER and (late or frame.is_async):
            owner, name = root.owner
            owner.facts.record((LATE_WRITE, name, root.path), cause)
        if not counts:
            return []
        if root.kind == MODULE:
            if cause.callee is None:
                cause = replace(cause, text=f"changes the {self.program.variable_name(root.owner)}")
            record((GLOBAL_WRITE, root.owner), cause)
        elif root.kind == OUTSIDE:
            record((HANDLER_WRITE,), cause)
        elif own is not None:
            record((PARAMETER_WRITE, own.owner, own.path), cause)
        else:
            # Whoever gets this closure can run it.
            owner = root.owner[0]
            owner.reaches_out = True
            owner.changed.update(frame.changed)
            return self.classify_leak(frame, root, (), cause)
        return []

    def export_late_changes(self: Any, frame: Frame) -> None:
        """Name the parts of the result that can change after the function returned."""
        if not frame.late:
            return
        for start in frame.results:
            for key, (_, paths) in places(start).items():
                for path in paths:
                    if (key, False) in frame.late:
                        frame.facts.record((RESULT_WRITE, path), frame.late[key, False])
                    if (key, True) in frame.late:
                        below = path if path[-1:] == (REACHABLE,) else (*path, REACHABLE)
                        frame.facts.record((RESULT_WRITE, below), frame.late[key, True])

    @staticmethod
    def classify_leak(frame: Frame, root: Root, condition: tuple[str, ...], cause: Cause) -> list[Frame]:
        if root.kind == MODULE:
            frame.facts.record((ESCAPE, root.owner), cause)
        elif root.kind == PARAMETER:
            owner, name = root.owner
            owner.facts.record((LEAK, name, root.path, *condition), cause)
            return [owner]
        return []

    def write(
        self: Any,
        cell: Cell | None,
        node: ASTNode,
        text: str,
        callee: Any = None,
        of: Fact = (),
        *,
        path: tuple[str, ...] = (),
        help: str | None = None,
        stores: bool = True,
        given: bool = True,
    ) -> None:
        """Record a change of a part of a value. Without `given`, it is one that the callee made and still has."""
        if cell is None:
            return
        cause = Cause(self.literal or node, self.home, text, callee, of, help)
        below = path[-1:] == (REACHABLE,)
        cells = [cell]
        for name in path[:-1] if below else path:
            cells.append(cells[-1].field(name))
        holders = None if given else tuple(cells if below else cells[:-1])
        late = self.late or not given
        early = not (late or below or self.has_closures) and cells[-1].find().fresh is self.step
        self.frame.writes.append(Change(cells[-1], cause, below, late, holders, stores, early))

    def leak(
        self: Any, cells: Iterable[Cell | None], node: ASTNode, text: str, condition: tuple[str, ...] = ()
    ) -> None:
        cause = Cause(self.literal or node, self.home, text)
        self.frame.leaks.extend((cell, condition, cause) for cell in cells if cell is not None)

    # What a caller learns.

    def roots_of(self: Any, cell: Cell) -> set[Root]:
        """The outside objects that a value is, or that calling it gives."""
        cell = cell.find()
        roots = set(cell.roots)
        for target in list(cell.functions.values()):
            roots |= self.function_roots(target)
        return roots

    def function_roots(self: Any, target: Any) -> set[Root]:
        """The objects outside of a function, other than its parameters, that its result can hold."""
        roots: set[Root] = set()
        seen: set[int] = set()
        pending = [target]
        while pending:
            target = pending.pop()
            target = target.function if isinstance(target, Specialized) else target
            if id(target) in seen:
                continue
            seen.add(id(target))
            if isinstance(target, Frame) and self.is_own(target):
                for part in reachable_cells(target.results):
                    roots |= part.roots
                    pending.extend(part.functions.values())
            else:
                unit = self.program.register(target) if isinstance(target, Frame) else self.program.unit(target)
                if unit is not None:
                    roots.update(root for _, root in self.program.facts(unit).result)
        return {root for root in roots if root.kind != PARAMETER}

    def is_own(self: Any, frame: Frame) -> bool:
        """Whether the values of a local function are values of this body."""
        return self.functions.get(id(frame.function)) is frame

    def summary(self: Any, frame: Frame) -> Facts:
        """What the frame does, with the outside objects named as its callers know them."""

        def kept(cell: Cell) -> list[Root]:
            return [root for root in map(frame.keep, self.roots_of(cell)) if root is not None]

        links: set[tuple[Root, Root]] = set()
        stores: set[Root] = set()
        cells = reachable_cells(frame.rooted)
        if not frame.reaches_out:
            cells = [cell for cell in cells if cell.folded]
        # A part is a place of its own in a cell that stands for many, so a write to its holder can fill it.
        filled = {id(cell) for cell in cells if id(cell) in frame.changed}
        filled |= {id(part.find()) for cell in cells if id(cell) in filled for part in cell.fields.values()}
        for cell in cells:
            roots = sorted(set(kept(cell)), key=repr)
            if not any(root.kind == PARAMETER for root in roots):
                continue
            if cell.whole:
                roots = [root for root in roots if root.path[-1:] != (REACHABLE,) or root.above() not in roots]
                if id(cell) in filled:
                    # Two parts of the cell can hold the same object now, and it does not say which ones.
                    links.update((root, root.below()) for root in roots)
            links.update((roots[0], other) for other in roots[1:])
            if cell.functions or cell.opaque:
                # A new value for the name of the parameter itself is no news to the caller.
                stores.update(root for root in roots if root.kind == PARAMETER and root.path)
        result: set[tuple[tuple[str, ...], Root]] = set()
        shared: set[tuple[tuple[str, ...], tuple[str, ...]]] = set()
        for cell in frame.results:
            found, same = result_structure(cell, kept)
            result |= found
            shared |= same
        return Facts(
            frame.facts.found, frame.facts.more, ordered(links), ordered(result), ordered(shared), ordered(stores)
        )

    def module_aliases(self: Any) -> dict[tuple[int, int], None]:
        """The module variables that the body can make the same object."""
        aliases: set[tuple[int, int]] = set()
        for cell in reachable_cells(self.rooted):
            first, *others = sorted(root.owner for root in self.roots_of(cell) if root.kind == MODULE) or [0]
            aliases.update((first, other) for other in others)
        return ordered(aliases)


def reachable_cells(starts: Iterable[Cell]) -> list[Cell]:
    seen: dict[int, Cell] = {}
    pending = [*starts]
    while pending:
        cell = pending.pop().find()
        if id(cell) not in seen:
            seen[id(cell)] = cell
            pending.extend(cell.fields.values())
    return list(seen.values())


__all__ = ["Frame", "FrameMixin", "LocalCall", "Specialized", "ValueCall"]
