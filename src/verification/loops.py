"""Loops: one iteration stands for all of them.

The variables that a loop changes get values of which nothing is known but the invariant. From that state the test and
the body are followed once. What the body leaves has to keep the invariant, and whatever leaves the loop, by its test or
by a `break`, goes on from there. So the state is the one before any test of the loop, also the last one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.analyzer.contracts.loops import body_of, checks_of, has_measure
from src.analyzer.types import BOOL, INT32, INT64, RangeType
from src.lexer import TokenOperator
from src.parser.schema import ASTNode, ASTType
from src.verification.program import NotModelled, is_list, nodes_of
from src.verification.script import WIDTHS, Ref, Script, Seq, Term, Value, constant, limits, number

State = tuple[str, dict[int, Term]]


@dataclass(slots=True)
class Loop:
    """A loop whose body is followed: the states that go back to its test, and the ones that leave it."""

    again: list[State] = field(default_factory=list)
    leaves: list[State] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class _Range:
    """`first..last`, which counts down when it starts above its end."""

    first: Value
    last: Value
    down: str
    inclusive: bool


@dataclass(frozen=True, slots=True)
class _Walk:
    """The elements of a list, in their order. When its length is not fixed, the loop can go on for ever."""

    source: Term
    is_fixed: bool


@dataclass(frozen=True, slots=True)
class _Lists:
    """The lists of before a loop as an iteration finds them, and what the loop can change of them."""

    before: dict[int, Seq]
    grown: set[int]
    written: set[int]
    own: set[int]
    settled: int
    touched: int


def _changed(loop: ASTNode) -> set[str]:
    """The names that the test or the body of a loop gives a new value."""
    targets = []
    for node in nodes_of(loop):
        if node.type == ASTType.ASSIGNMENT_EXPRESSION:
            targets.append(node.children[0])
        elif node.type == ASTType.DESTRUCTURING_ASSIGNMENT:
            targets.extend(nodes_of(node.children[1]))
    names = {ASTType.IDENTIFIER, ASTType.IDENTIFIER_PATTERN, ASTType.BINDING_PATTERN, ASTType.REST_PATTERN}
    return {str(target.value) for target in targets if target.type in names}


class LoopsMixin:
    script: Script
    path: str
    cells: dict[int, Term]

    def _loop(self: Any, node: ASTNode) -> None:
        if self._unrun:
            raise NotModelled("a loop of a function without a contract in the call of a lemma", node)
        source = self._source(node) if node.type == ASTType.FOR_STATEMENT else None
        values = source if isinstance(source, _Range) else None
        self._loop_checks(node, values and values.first, starts=True)
        for name in sorted(_changed(node)):
            if (cell := self._find(name)) is not None:
                if self._can_hold_list(self.cells[cell].kind):
                    raise NotModelled("a loop that gives a variable another list", node)
                self.cells[cell] = self._declared(self.kinds.get(cell, self.cells[cell].kind))
                if self._site is None and not name.startswith("."):
                    self.states[name] = self.cells[cell]
        lists = self._change_lists(node)
        walk = None
        if source is not None and values is None:
            walk = _Walk(source, not isinstance(source, Ref) or source.cell not in lists.grown)
        if values is None and not has_measure(node) and not (walk and walk.is_fixed):
            self.partial = True
        cursor = values and self._cursor(values, node)
        trusting, self._trusting = self._trusting, True  # The same check ran right before.
        for check in checks_of(node):
            if not any(place == id(check) for place, _ in self.refused):
                self._read_check(node, check, cursor, lambda goal, _: self._assume(goal))
        self._trusting = trusting
        loop = Loop()
        self.frame.loops.append(loop)
        self.loops += 1
        self.inside += 1
        if values is not None:
            self._branch(
                self._takes(values, cursor),
                lambda: self._iteration(node, cursor),
                lambda: self._leave(loop.leaves),
            )
        elif walk is not None:
            place = self._place(walk)
            self._branch(
                self.script.compare("<", place, self._length(self._contents(walk.source))).term,
                lambda: self._iteration(node, *self._found_at(node, walk, place)),
                lambda: self._leave(loop.leaves),
            )
        elif node.value is None:
            self._statements(body_of(node))
        else:
            self._branch(
                self._boolean(node.value),
                lambda: self._statements(body_of(node)),
                lambda: self._leave(loop.leaves),
            )
        if self.path != "false":
            self._leave(loop.again)
        self.frame.loops.pop()
        self._check_lists(lists, loop, node)
        if self._merge(loop.again):
            following = None
            if values is not None:
                following = self._following(node, values, cursor, loop)
            self._loop_checks(node, following, starts=False)
        self.inside -= 1
        self._merge(loop.leaves)
        self._join_measures(node)

    def _leave(self, states: list[State]) -> None:
        """End the way that is followed, whose state goes on in another place."""
        states.append((self.path, dict(self.cells)))
        self.path = "false"

    def _merge(self: Any, states: list[State]) -> bool:
        """Go on from states of which only one can be the real one."""
        if not states:
            self.path = "false"
            return False
        (self.path, self.cells), *others = states
        for path, cells in others:
            self.cells = self._join_cells(path, cells, self.cells)
            self.path = self.script.either(path, self.path)
        return True

    def _jump(self: Any, node: ASTNode) -> None:
        loop = self.frame.loops[-1]
        self._leave(loop.leaves if node.type == ASTType.BREAK_STATEMENT else loop.again)

    # The contract.

    def _loop_checks(self: Any, node: ASTNode, variable: Value | None, *, starts: bool, named: bool = True) -> None:
        """What has to hold before the first test of a loop, or before the next one."""

        def oblige(goal: str, check: ASTNode) -> None:
            clause = check.metadata["contract"]
            source = f"`{clause.metadata['source_text']}`"
            if clause.value == "decreases":
                self._oblige(goal, f"the value of {source} gets smaller in each iteration", check)
            else:
                when = "before the loop" if starts else "after each iteration"
                self._oblige(goal, f"{source} holds {when}", check, clause.metadata.get("message"))

        for check in checks_of(node):
            if starts and check.metadata["contract"].value == "decreases":
                continue  # There is no value to compare with.
            if named or not check.metadata["names_variable"]:
                with self._watch(check, can_go=self._site is None and self._is_code_of_function()):
                    self._read_check(node, check, variable, oblige)

    def _read_check(self: Any, node: ASTNode, check: ASTNode, variable: Value | None, use: Any) -> None:
        """Read a clause with the names around the loop, and the variable of a range."""
        self.frame.scopes.append({})
        if variable is not None:
            self._declare(str(node.value[0].value), variable)
        with self._specification():
            holds = self._boolean(check.children[0])
        use(holds, check)
        self.frame.scopes.pop()

    def _measure_check(self: Any, node: ASTNode) -> None:
        source = node.metadata["contract"].metadata["source_text"]
        text = f"the value of `{source}` is at least 0 when an iteration starts"
        with self._watch(node, can_go=self._site is None and self._is_code_of_function()):
            self._oblige(self._boolean(node.children[0]), text, node)

    def _join_measures(self: Any, node: ASTNode) -> None:
        """The value of a `decreases` goes with its checks: the last value, and the two that compare it."""
        start = 0
        for smaller in checks_of(node):
            if smaller.metadata["contract"].value == "decreases":
                assignment, positive = body_of(node)[start : start + 2]
                start += 2
                group = [self.checks.get(id(item)) for item in (assignment.children[1], smaller, positive)]
                if None not in group:
                    group[0].needs = set().union(*(item.needs for item in group))
                    group[0].uses = set().union(*(item.uses for item in group))

    # Ranges.

    def _source(self: Any, node: ASTNode) -> _Range | Term:
        """What a `for` goes over."""
        source = node.children[len(node.value)]
        kind = self.frame.types.get(id(source))
        if kind is not None and is_list(kind):
            return self._any(source)  # type: ignore[no-any-return]
        if source.type != ASTType.RANGE_EXPRESSION or not isinstance(kind, RangeType) or kind.element not in WIDTHS:
            raise NotModelled("a loop over something other than a list or a range like `0..n`", node)
        first, last = (self._plain(self._convert(bound, kind.element), bound) for bound in source.children)
        down = self.script.compare(">", first, last).term
        return _Range(first, last, down, source.value == TokenOperator.RANGE_INCLUSIVE)

    def _within_range(self: Any, item: Value, source: ASTNode, node: ASTNode) -> str:
        """Whether a range that is written out, which can count down, has a number."""
        kinds = {item.kind, self.frame.types[id(source)].element}
        kind = item.kind if len(kinds) == 1 else INT64 if INT64 in kinds else INT32
        item = self._widened(item, kind, node)
        first, last = (self._widened(self._value(bound), kind, bound) for bound in source.children)
        end = "<=" if source.value == TokenOperator.RANGE_INCLUSIVE else "<"

        def between(low: Value, high: Value, start: str, stop: str) -> str:
            compare = self.script.compare
            return self.script.both(compare(start, low, item).term, compare(stop, item, high).term)

        up, down = between(first, last, "<=", end), between(last, first, end, "<=")
        return f"(ite {self.script.compare('>', first, last).term} {down} {up})"

    def _either_way(self, values: _Range, up: str, down: str) -> str:
        return f"(ite {values.down} {down} {up})"

    def _cursor(self: Any, values: _Range, node: ASTNode) -> Value:
        """The next value of a range before some test, from its first value to the first one that it does not take."""
        cursor = self.script.declare(values.first.kind)
        name = str(node.value[0].value)
        if self._site is None and name != "_":
            self.states[name] = cursor

        def compare(operator: str, left: Value, right: Value) -> str:
            return self.script.compare(operator, left, right).term

        ends = []
        for operator, step in (("<=", 1), (">=", -1)):
            end = compare(operator, cursor, values.last)
            if values.inclusive:
                after = self.script.step(values.last, step)
                past = f"(and {compare('==', cursor, after)} (not {compare(operator, after, values.last)}))"
                end = f"(or {end} {past})"
            ends.append(end)
        started = self._either_way(values, compare(">=", cursor, values.first), compare("<=", cursor, values.first))
        self._assume(f"(and {started} {self._either_way(values, *ends)})")
        return cursor

    def _takes(self: Any, values: _Range, cursor: Value) -> str:
        """The test of a range."""
        same = "=" if values.inclusive else ""
        up, down = (self.script.compare(f"{side}{same}", cursor, values.last).term for side in "<>")
        return self.script.define(BOOL, self._either_way(values, up, down)).term

    def _iteration(self: Any, node: ASTNode, *values: Term) -> None:
        self.frame.scopes.append({})
        for name, value in zip(node.value, values, strict=True):
            self._declare(str(name.value), value)
        self._statements(body_of(node))
        self.frame.scopes.pop()

    def _following(self: Any, node: ASTNode, values: _Range, cursor: Value, loop: Loop) -> Value:
        """The value of the next iteration. A loop ends without a test when its type does not have that value."""
        kind = cursor.kind
        up, down = self.script.step(cursor, 1), self.script.step(cursor, -1)
        following = self.script.choose(values.down, down, up)
        lowest, highest = (constant(limit, kind) for limit in limits(kind))
        if values.inclusive and number(values.last) in {None, *limits(kind)}:
            at_end = self._either_way(
                values,
                self.script.compare("==", cursor, highest).term,
                self.script.compare("==", cursor, lowest).term,
            )
            stops = self.script.define(BOOL, at_end).term

            def end() -> None:
                self._loop_checks(node, None, starts=False, named=False)
                self._leave(loop.leaves)

            self._branch(stops, end, lambda: None)
        return following

    # Lists.

    def _change_lists(self: Any, node: ASTNode) -> _Lists:
        """Forget the elements of each list that an iteration can change."""
        grown: set[int] = set()
        changed: set[int] = set()
        for item in nodes_of(node):
            inner = item.children[0] if item.type == ASTType.CLASS_MEMBER_ACCESS and item.children else item
            if inner is not item and str(inner.metadata.get("builtin_member")).startswith(("list.", "array.")):
                if inner.value not in {"get", "contains"}:
                    (changed if inner.value == "set" else grown).update(self._lists_of(str(item.value)))
            elif inner.type == ASTType.CALL_EXPRESSION and self.program.follows(inner.metadata.get("resolved_symbol")):
                if not inner.metadata["resolved_symbol"].declaration.value.is_pure:
                    grown |= self.objects - self.own
                    for argument in inner.children:
                        if argument.type == ASTType.IDENTIFIER:
                            grown.update(self._lists_of(str(argument.value)))
        for cell in (grown | changed) & self.cells.keys():
            old = self.cells[cell]
            self.cells[cell] = self._unknown(old.kind, None if cell in grown else old.length)
        if self._site is None:
            names = {name: cell for scope in self.frame.scopes for name, cell in scope.items()}
            for name, cell in names.items():
                value = self.cells[cell]
                if isinstance(value, Ref) and value.cell in grown | changed:
                    self.states[name] = self.cells[value.cell]
        before = {cell: self.cells[cell] for cell in self.objects & self.cells.keys()}
        return _Lists(before, grown, changed, set(self.own), self.settled, self.touched)

    @staticmethod
    def _length(value: Term) -> Value:
        assert isinstance(value, Seq)
        return value.length

    def _lists_of(self: Any, name: str) -> set[int]:
        cell = self._find(name)
        value = self.cells[cell] if cell is not None else None
        return {value.cell} if isinstance(value, Ref) else set()

    def _check_lists(self: Any, lists: _Lists, loop: Loop, node: ASTNode) -> None:
        """An iteration has to leave the lists as the next one finds them, also where no name shows the change."""
        for cell, before in lists.before.items():
            for _, cells in loop.again:
                after = cells[cell]
                if (
                    cell in lists.grown
                    or after == before
                    or cell in lists.written
                    and self._length(after) == self._length(before)
                ):
                    continue
                raise NotModelled("a loop that changes a list in a function that it calls", node)
        if not lists.own & lists.before.keys() <= self.own:
            raise NotModelled("a loop that gives a list to other code", node)
        if self.settled != lists.settled and self.touched != lists.touched:
            raise NotModelled("a loop that calls a function and chooses between two lists", node)

    def _place(self: Any, walk: _Walk) -> Value:
        """The index of the next element before some test."""
        place = self.script.declare(INT64)
        zero = constant(0, INT64)
        self._assume(self.script.compare(">=", place, zero).term)
        if walk.is_fixed:
            last = self._length(self._contents(walk.source))
            starts = self.script.compare("==", place, zero).term
            self._assume(self.script.either(starts, self.script.compare("<=", place, last).term))
        return place

    def _found_at(self: Any, node: ASTNode, walk: _Walk, place: Value) -> list[Term]:
        """What an iteration gives to its names."""
        found = [place, self._read(self._contents(walk.source), place)][-len(node.value) :]
        for name, value in zip(node.value, found, strict=True):
            # A pattern has a hidden name.
            if self._site is None and name.value != "_" and not str(name.value).startswith("."):
                self.states[str(name.value)] = value
        return found


__all__ = ["Loop", "LoopsMixin"]
