"""The functions of a body, and what each one does once the whole body is read."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from typing import Any

from src.analyzer.purity.cells import MODULE, OUTSIDE, PARAMETER, Cell, Root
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
    outside_parts,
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
        self.defaults: dict[str, Frame] = {}
        self.result = Cell()
        self.done = False
        self.writes: list[tuple[Cell, Cause]] = []
        self.leaks: list[tuple[Cell, tuple[str, ...], Cause]] = []
        self.local_calls: list[LocalCall] = []
        self.captured: list[Cell] = []
        self.captured_writes: dict[int, Cell] = {}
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

    def finish(self: Any) -> None:
        while any([self.decide(call) for call in self.value_calls]):
            pass
        known = -1
        while known != (known := sum(len(frame.facts.found) + len(frame.captured_writes) for frame in self.frames)):
            for frame in self.frames:
                self.frame = frame
                for call in frame.local_calls:
                    self.apply_local_call(call)
                self.settle(frame)

    def apply_local_call(self: Any, call: LocalCall) -> None:
        """Add what a local function is known to do so far, once for each fact."""
        callee = call.callee
        facts = callee.facts.promised() if callee.is_pure else callee.facts
        new = {fact: cause for fact, cause in facts.found.items() if fact not in call.applied}
        call.applied.update(new)
        self.apply_effects(Facts(new), callee.function, call.arguments, call.node, call.bindings, callee.name)
        for cell in list(callee.captured_writes.values()) if not callee.is_pure else ():
            if id(cell) not in call.applied:
                call.applied.add(id(cell))
                if call.recursive:
                    self.frame.captured.append(cell)
                self.write(cell, call.node, self.calls(callee.name), callee.function, (CAPTURE_WRITE,))

    def settle(self: Any, frame: Frame) -> None:
        """Turn the writes and leaks of a function into facts."""
        captured = {id(part) for cell in frame.captured for part in cell.reachable()}
        for cell, cause in frame.writes:
            self.classify(frame, cell.find(), cause, captured)
        for cell, condition, cause in frame.leaks:
            for part in cell.reachable():
                for root in self.roots_of(part):
                    self.classify_leak(frame, root, condition, cause)

    def classify(self: Any, frame: Frame, cell: Cell, cause: Cause, captured: set[int]) -> None:
        record = frame.facts.record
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
                self.classify_leak(frame, root, (), cause)
        if id(cell) in captured:
            record((CAPTURE_WRITE,), cause)
            frame.captured_writes[id(cell)] = cell

    @staticmethod
    def classify_leak(frame: Frame, root: Root, condition: tuple[str, ...], cause: Cause) -> None:
        if root.kind == MODULE:
            frame.facts.record((ESCAPE, root.owner), cause)
        elif root.kind == PARAMETER:
            owner, name = root.owner
            owner.facts.record((LEAK, name, root.path, *condition), cause)

    def write(self: Any, cell: Cell | None, node: ASTNode, text: str, callee: Any = None, of: Fact = ()) -> None:
        if cell is not None:
            self.frame.writes.append((cell, Cause(self.literal or node, self.home, text, callee, of)))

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
        aliases: set[tuple[int, int]] = set()
        stores: set[Root] = set()
        for cell in self.outside_cells():
            roots = sorted(kept(cell), key=repr)
            variables = [root.owner for root in roots if root.kind == MODULE]
            aliases.update((variables[0], other) for other in variables[1:])
            if any(root.kind == PARAMETER for root in roots):
                links.update((roots[0], other) for other in roots[1:])
                if cell.functions or cell.opaque:
                    # A new value for the name of the parameter itself is no news to the caller.
                    stores.update(root for root in roots if root.kind == PARAMETER and root.path)
        return Facts(
            frame.facts.found,
            frame.facts.more,
            frozenset(links),
            outside_parts(frame.result, kept),
            frozenset(stores),
            frozenset(aliases),
        )

    def outside_cells(self: Any) -> Iterator[Cell]:
        seen: set[int] = set()
        for start in self.rooted:
            for cell in start.reachable():
                if id(cell) not in seen:
                    seen.add(id(cell))
                    yield cell


__all__ = ["Frame", "FrameMixin", "LocalCall", "Specialized", "ValueCall"]
