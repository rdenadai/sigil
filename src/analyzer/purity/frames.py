"""The functions of a body, and what each one does once the whole body is read."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Any

from src.analyzer.purity.cells import MODULE, OUTSIDE, PARAMETER, Cell, Root, join
from src.analyzer.purity.facts import (
    CAPTURE_WRITE,
    ESCAPE,
    GLOBAL_WRITE,
    HANDLER_WRITE,
    LEAK,
    PARAMETER_WRITE,
    Cause,
    Fact,
    Facts,
    result_structure,
)
from src.analyzer.types import FunctionType, SemanticType
from src.parser.schema import ASTNode


@dataclass(eq=False, slots=True)
class LocalCall:
    """A call of a local function, whose facts are complete only when the body is."""

    callee: Frame
    arguments: dict[str, Cell | None]
    node: ASTNode
    bindings: dict[str, SemanticType]
    # The callee contains the call, or the closure that makes it.
    recursive: bool = False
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
        # The cells that stand for a parameter or a part of one.
        self.rooted: list[Cell] = []
        self.defaults: dict[str, Frame] = {}
        self.result = Cell()
        self.done = False
        self.writes: list[tuple[Cell, Cause]] = []
        self.leaks: list[tuple[Cell, tuple[str, ...], Cause]] = []
        self.local_calls: list[LocalCall] = []
        self.captured: list[Cell] = []
        self.captured_writes: dict[int, Cell] = {}
        # How many writes and leaks are facts already.
        self.settled = (0, 0)
        # What the scanner knew around the function.
        self.around: Any = None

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
        settled = -1
        while settled != Cell.changes:
            self.join_calls()
            settled = Cell.changes
            self.settle_all()

    def join_calls(self: Any) -> None:
        """Repeat the calls of the body until no more values can be the same object, or the same function.

        A call can find its callee before a later statement completes what the callee is, or what it gives.
        """
        known = -1
        while known != (known := Cell.changes):
            self.summaries = {}
            while any([self.decide(call) for call in self.value_calls]):
                pass
            calls = [call for frame in self.frames for call in frame.local_calls if not call.recursive]
            for call in calls:
                self.join_call(call)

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
            join(call.result, callee.result)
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

    def apply_local_call(self: Any, call: LocalCall) -> None:
        """Add what a local function is known to do so far, once for each fact."""
        callee = call.callee
        facts = callee.facts.promised(callee.name) if callee.is_pure else callee.facts
        new = {fact: cause for fact, cause in facts.found.items() if fact not in call.applied}
        call.applied.update(new)
        self.apply_effects(Facts(new), callee.function, call.arguments, call.node, call.bindings, callee.name)
        for cell in list(callee.captured_writes.values()) if not callee.is_pure else ():
            if id(cell) not in call.applied:
                call.applied.add(id(cell))
                if call.recursive:
                    self.frame.captured.append(cell)
                    self.frame.settled = 0, 0
                self.write(cell, call.node, self.calls(callee.name), callee.function, (CAPTURE_WRITE,))

    def settle(self: Any, frame: Frame) -> list[Frame]:
        """Turn the new writes and leaks of a function into facts, and return the other functions that get some."""
        writes, leaks = frame.settled
        frame.settled = len(frame.writes), len(frame.leaks)
        owners: list[Frame] = []
        if writes < len(frame.writes):
            captured = {id(part) for cell in frame.captured for part in cell.reachable()}
            for cell, cause in frame.writes[writes:]:
                owners += self.classify(frame, cell.find(), cause, captured)
        for cell, condition, cause in frame.leaks[leaks:]:
            for part in cell.reachable():
                for root in self.roots_of(part):
                    owners += self.classify_leak(frame, root, condition, cause)
        return owners

    def classify(self: Any, frame: Frame, cell: Cell, cause: Cause, captured: set[int]) -> list[Frame]:
        record = frame.facts.record
        owners: list[Frame] = []
        for root in self.roots_of(cell):
            if root.kind == MODULE:
                if cause.callee is None:
                    cause = replace(cause, text=f"changes the {self.program.variable_name(root.owner)}")
                record((GLOBAL_WRITE, root.owner), cause)
            elif root.kind == OUTSIDE:
                record((HANDLER_WRITE,), cause)
            elif (own := frame.keep(root)) is not None:
                record((PARAMETER_WRITE, own.owner, own.path), cause)
            else:
                # Whoever gets this closure can run it.
                owners += self.classify_leak(frame, root, (), cause)
        if id(cell) in captured:
            record((CAPTURE_WRITE,), cause)
            frame.captured_writes[id(cell)] = cell
        return owners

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
        help: str | None = None,
    ) -> None:
        if cell is not None:
            self.frame.writes.append((cell, Cause(self.literal or node, self.home, text, callee, of, help)))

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
                for part in target.result.reachable():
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
        for cell in reachable_cells(frame.rooted):
            roots = sorted(kept(cell), key=repr)
            if any(root.kind == PARAMETER for root in roots):
                links.update((roots[0], other) for other in roots[1:])
                if cell.functions or cell.opaque:
                    # A new value for the name of the parameter itself is no news to the caller.
                    stores.update(root for root in roots if root.kind == PARAMETER and root.path)
        result, shared = result_structure(frame.result, kept)
        return Facts(frame.facts.found, frame.facts.more, frozenset(links), result, shared, frozenset(stores))

    def module_aliases(self: Any) -> frozenset[tuple[int, int]]:
        """The module variables that the body can make the same object."""
        aliases: set[tuple[int, int]] = set()
        for cell in reachable_cells(self.rooted):
            first, *others = sorted(root.owner for root in self.roots_of(cell) if root.kind == MODULE) or [0]
            aliases.update((first, other) for other in others)
        return frozenset(aliases)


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
