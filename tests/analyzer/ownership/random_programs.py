"""Random functions with `linear` variables, and a model that runs each of their paths.

The model shares nothing with the analyzer. It is an interpreter in which every condition can go both ways, every loop
can run a few times, every `try` can fail, and the caller can resume an effect zero, one or two times. It counts how
often each object was finished.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from random import Random
from typing import Any

# A node is a tuple: its kind, then its parts.
Node = tuple[Any, ...]
# What runs after an expression or a statement. It gets the `handle` expressions that are still around it.
Next = Callable[["Handlers"], None]
Handlers = tuple[tuple["Node | None", Next], ...]

SIGNATURE = "(c: bool) -> Result[int32, string] & {Ask}"


class Generator:
    def __init__(self, random: Random) -> None:
        self.random = random
        self.names = 0

    def program(self) -> list[Node]:
        return [("open", self.name()), *self.block([f"t{self.names}"], 3, loop=False, suspends=True), ("return",)]

    def name(self) -> str:
        self.names += 1
        return f"t{self.names}"

    def block(self, alive: list[str], depth: int, *, loop: bool, suspends: bool) -> list[Node]:
        """Statements that often finish what they open. `alive` are the variables that nothing finished so far."""
        alive, inner, statements = list(alive), [], []
        for _ in range(self.random.randint(1, 3)):
            if self.random.random() < 0.2:
                name = self.name()
                statements.append(("open", name))
                alive.append(name)
                inner.append(name)
            statement, finished = self.statement(alive, depth, loop=loop, suspends=suspends)
            statements.append(statement)
            alive = [name for name in alive if name not in finished]
            if statement[0] in {"break", "continue", "return", "stop"}:
                return statements
        statements.extend(("finish", name) for name in inner if name in alive and self.random.random() < 0.9)
        return statements

    def statement(self, alive: list[str], depth: int, *, loop: bool, suspends: bool) -> tuple[Node, list[str]]:
        kinds = ["finish"] * 5 + ["store", "value", "value", "try", "match", "match", "part"]
        kinds += ["handle"] * 4 + ["perform"] if suspends else []
        if depth > 0:
            kinds += ["if", "if", "if", "loop", "for", "attempt", "attempt", "cleanup", "cleanup"]
        if depth < 3:
            kinds += ["return", "stop"] + (["break", "continue"] if loop else [])
        kind = self.random.choice(kinds)
        name = self.random.choice(alive) if alive else None
        if kind in {"finish", "store", "part"}:
            return ((kind, name), [name]) if name else (("value", ("number",)), [])
        if kind in {"value", "perform", "try", "return", "stop", "break", "continue"}:
            return (kind, self.expression(alive, 2)) if kind == "value" else (kind,), []
        if kind == "match":
            guard = self.condition(alive, 1) if self.random.random() < 0.6 else None
            values = [self.expression(alive, 1) for _ in range(2)]
            if name and self.random.random() < 0.4:
                values = [("commit", name), ("commit", name)]
            return ("match", self.random.choice(["0", "k"]) if guard else "0", guard, *values), []
        if kind == "handle":
            computation = self.expression(alive, 2, suspends=True)
            clause = (self.random.randint(0, 2), self.random.random() < 0.3)
            inner = (self.random.randint(0, 2), self.random.random() < 0.5) if self.random.random() < 0.3 else None
            return ("handle", computation, clause, inner), []

        def block(*, suspends: bool = suspends, loop: bool = loop, finish: bool = False) -> list[Node]:
            before: list[Node] = [("finish", name)] if finish and name else []
            return [*before, *self.block([] if before else alive, depth - 1, loop=loop, suspends=suspends)]

        finish = self.random.random() < 0.5
        finished = [name] if finish and name else []
        if kind == "if":
            condition = self.condition(alive, 1)
            otherwise = block(finish=finish) if finish or self.random.random() < 0.5 else None
            return ("if", condition, block(finish=finish), otherwise), finished
        if kind == "loop":
            return ("loop", self.condition(alive, 1), block(loop=True)), []
        if kind == "for":
            return ("for", block(loop=True)), []
        if kind == "attempt":
            return ("attempt", block(finish=finish), block(finish=finish)), finished
        # The compiler accepts no effect and no jump in a `finally`.
        clean: list[Node] = [("finish", name)] if finish and name else [("value", self.expression(alive, 1))]
        return ("cleanup", block() if not finish else [("try",), ("value", ("number",))], clean), finished

    def expression(self, alive: list[str], depth: int, *, suspends: bool = False) -> Node:
        kinds = ["number", *(["perform"] * 3 if suspends else []), *(["field", "field", "commit"] if alive else [])]
        if depth > 0:
            kinds += ["add", "add", "choose", *(["two"] if alive else [])]
        kind = self.random.choice(kinds)
        name = self.random.choice(alive) if alive else None
        if kind in {"number", "perform"}:
            return (kind,)
        if kind in {"field", "commit"}:
            return (kind, name)

        def part() -> Node:
            return self.expression(alive, depth - 1, suspends=suspends)

        if kind == "two":
            return ("two", name, part())
        return ("add", part(), part()) if kind == "add" else ("choose", self.condition(alive, 0), part(), part())

    def condition(self, alive: list[str], depth: int) -> Node:
        kind = self.random.choice(["unknown", "unknown", "positive", *(["and", "or"] if depth > 0 else [])])
        if kind == "unknown":
            return ("unknown",)
        if kind == "positive":
            return ("positive", self.expression(alive, 0))
        return (kind, self.condition(alive, depth - 1), self.condition(alive, depth - 1))


def small_programs() -> Iterator[list[Node]]:
    """Every program that opens `t`, runs one short statement, and returns, with `t` finished before that or not.

    A rule that is the only one to reject a program is rare in the random programs, and has to be here.
    """
    parts: list[Node] = [("number",), ("field", "t"), ("commit", "t"), ("perform",)]
    values = [*parts, *(("add", first, second) for first in parts for second in parts)]
    values += [("two", "t", part) for part in parts]
    simple: list[Node] = [("unknown",), *(("positive", part) for part in parts)]
    conditions = [*simple, *((name, first, second) for name in ("and", "or") for first in simple for second in simple)]
    clauses = [(resumes, performs) for resumes in range(3) for performs in (False, True)]
    statements: list[Node] = [("value", value) for value in values]
    statements += [
        ("value", ("choose", condition, first, second)) for condition in simple for first in parts for second in parts
    ]
    statements += [
        ("match", pattern, guard, first, second)
        for pattern in ("0", "k")
        for guard in simple
        for first in parts[:3]
        for second in parts[:3]
    ]
    statements += [("if", condition, [("value", ("number",))], None) for condition in conditions]
    statements += [("handle", part, clause, None) for part in (("number",), ("perform",)) for clause in clauses]
    for statement in statements:
        for end in ([], [("finish", "t")]):
            yield [("open", "t"), statement, *end, ("return",)]


# The program as text.


def text(node: Node) -> str:
    match node:
        case ("number",):
            return "1"
        case ("perform",):
            return "asks()"
        case ("field", name):
            return f"{name}.n"
        case ("commit", name):
            return f"{name}.commit()"
        case ("two", name, value):
            return f"two({name}, {text(value)})"
        case ("add", left, right):
            return f"({text(left)} + {text(right)})"
        case ("choose", condition, first, second):
            return f"({text(condition)} ? {text(first)} : {text(second)})"
        case ("unknown",):
            return "c"
        case ("positive", value):
            return f"({text(value)} > 0)"
        case (operator, left, right):
            return f"({text(left)} {operator} {text(right)})"
    raise AssertionError(node)


def source(statements: list[Node]) -> str:
    return "\n".join(lines(statements)) + "\n"


def indented(statements: list[Node]) -> list[str]:
    return [f"    {line}" for line in lines(statements)]


def clause_lines(clause: tuple[int, bool]) -> list[str]:
    resumes, performs = clause
    body = ["let a = asks()"] if performs else []
    body += [f"let r{index} = resume {index}" for index in range(resumes)] + ["return 1"]
    return ["    effect Ask.ask(q):", *(f"        {line}" for line in body)]


def lines(statements: list[Node]) -> list[str]:
    result: list[str] = []
    for index, node in enumerate(statements):
        match node:
            case ("open", name):
                result.append(f"linear let {name} = Tx()")
            case ("finish", name):
                result.append(f"{name}.commit()")
            case ("store", name):
                result.append(f"let kept{index} = [{name}]")
            case ("part", name):
                result += [f"let part{index} = match ({name}, 1):", "    (x, 1) => x.commit()", "    _ => 1"]
            case ("value", value):
                result.append(f"print({text(value)})")
            case ("perform",):
                result.append("print(asks())")
            case ("try",):
                result.append("print(try may())")
            case ("return",):
                result.append("return Ok(1)")
            case ("stop",):
                result.append("assert false")
            case ("break",) | ("continue",):
                result.append(node[0])
            case ("match", pattern, guard, first, second):
                when = f" if {text(guard)}" if guard else ""
                result += [
                    f"let m{index} = match 1:",
                    f"    {pattern}{when} => {text(first)}",
                    f"    _ => {text(second)}",
                ]
            case ("handle", computation, clause, inner):
                value = text(computation)
                result.append(f"let h{index} = handle {'(handle ' * (inner is not None)}{value}:")
                if inner is not None:
                    *start, last = clause_lines(inner)
                    result += [*start, f"{last}) + 1:"]
                result += clause_lines(clause)
            case ("if", condition, first, second):
                result += [f"if {text(condition)}:", *indented(first)]
                result += ["else:", *indented(second)] if second is not None else []
            case ("loop", condition, body):
                result += [f"loop {text(condition)}:", *indented(body)]
            case ("for", body):
                result += ["for i in range(3):", *indented(body)]
            case ("attempt", body, caught):
                result += ["try:", *indented(body), "catch e:", *indented(caught)]
            case ("cleanup", body, clean):
                result += ["try:", *indented(body), "finally:", *indented(clean)]
            case _:
                raise AssertionError(node)
    return result


# The model.


class Stop(Exception):
    """The program stops, and every obligation with it."""


class Wrong(Exception):
    pass


class Run:
    """One path. `choices` answers the first open questions. Later ones get the first answer, or a random one."""

    def __init__(self, choices: list[int], random: Random | None = None) -> None:
        self.random = random
        self.choices = choices
        self.asked: list[int] = []
        self.finished: list[int] = []
        self.steps = 0

    def choose(self, count: int) -> int:
        index = len(self.asked)
        self.asked.append(count)
        if index == len(self.choices):
            self.choices.append(self.random.randrange(count) if self.random else 0)
        return self.choices[index]

    def run(self, statements: list[Node]) -> None:
        def end(handlers: Handlers) -> None:
            assert not handlers

        def unreachable(handlers: Handlers) -> None:
            raise AssertionError

        exits = {"return": end, "error": end, "break": unreachable, "continue": unreachable}
        try:
            self.block(statements, {}, exits, (), end)
        except Stop:
            return
        if any(count != 1 for count in self.finished):
            raise Wrong("an object stays open")

    def use(self, item: int) -> None:
        if self.finished[item]:
            raise Wrong("an object is used after its end")

    def finish(self, item: int) -> None:
        self.use(item)
        self.finished[item] += 1

    # Statements.

    def block(
        self, statements: list[Node], names: dict[str, int], exits: dict[str, Next], around: Handlers, then: Next
    ) -> None:
        if not statements:
            return then(around)
        node, *rest = statements

        def go_on(handlers: Handlers) -> None:
            self.block(rest, names, exits, handlers, then)

        match node:
            case ("open", name):
                self.finished.append(0)
                names = {**names, name: len(self.finished) - 1}
                go_on(around)
            case ("finish", name) | ("store", name) | ("part", name):
                self.finish(names[name])
                go_on(around)
            case ("value", value):
                self.value(value, names, around, go_on)
            case ("perform",):
                self.perform(around, go_on)
            case ("try",):
                (exits["error"] if self.choose(2) else go_on)(around)
            case ("return",) | ("break",) | ("continue",):
                exits[node[0]](around)
            case ("stop",):
                raise Stop
            case ("match", pattern, guard, first, second):

                def other(handlers: Handlers) -> None:
                    self.value(second, names, handlers, go_on)

                def taken(handlers: Handlers) -> None:
                    self.value(first, names, handlers, go_on)

                if pattern == "0" and self.choose(2):
                    other(around)
                elif guard is None:
                    taken(around)
                else:
                    self.condition(guard, names, around, taken, other)
            case ("handle", computation, clause, inner):

                def compute(handlers: Handlers) -> None:
                    self.value(computation, names, handlers, leave_handle)

                if inner is None:
                    compute(((clause, go_on), *around))
                else:
                    compute(((inner, leave_handle), (clause, go_on), *around))
            case ("if", condition, first, second):

                def yes(handlers: Handlers) -> None:
                    self.block(first, names, exits, handlers, go_on)

                def no(handlers: Handlers) -> None:
                    self.block(second or [], names, exits, handlers, go_on)

                self.condition(condition, names, around, yes, no)
            case ("loop", _, body) | ("for", body):
                self.loop(node, body, names, exits, around, go_on, 0)
            case ("attempt", body, caught):

                def catch(handlers: Handlers) -> None:
                    self.block(caught, names, exits, handlers, go_on)

                self.block(body, names, {**exits, "error": catch}, around, go_on)
            case ("cleanup", body, clean):

                def cleaned(after: Next) -> Next:
                    return lambda handlers: self.block(clean, names, exits, handlers, after)

                inside = {kind: cleaned(after) for kind, after in exits.items()}
                self.block(body, names, inside, around, cleaned(go_on))
            case _:
                raise AssertionError(node)

    def loop(
        self,
        node: Node,
        body: list[Node],
        names: dict[str, int],
        exits: dict[str, Next],
        around: Handlers,
        then: Next,
        turn: int,
    ) -> None:
        def again(handlers: Handlers) -> None:
            self.loop(node, body, names, exits, handlers, then, turn + 1)

        def enter(handlers: Handlers) -> None:
            self.block(body, names, {**exits, "break": then, "continue": again}, handlers, again)

        if node[0] == "loop":
            if turn == 3:
                raise Stop  # Longer runs show nothing new.
            self.condition(node[1], names, around, enter, then)
        elif turn < 2 and self.choose(2) == 0:
            enter(around)
        else:
            then(around)

    # Expressions.

    def value(self, node: Node, names: dict[str, int], around: Handlers, then: Next) -> None:
        match node:
            case ("number",):
                then(around)
            case ("perform",):
                self.perform(around, then)
            case ("field", name):
                self.use(names[name])
                then(around)
            case ("commit", name):
                self.finish(names[name])
                then(around)
            case ("two", name, value):

                def call(handlers: Handlers) -> None:
                    self.use(names[name])
                    then(handlers)

                self.value(value, names, around, call)
            case ("add", left, right):
                self.value(left, names, around, lambda handlers: self.value(right, names, handlers, then))
            case ("choose", condition, first, second):
                self.condition(
                    condition,
                    names,
                    around,
                    lambda handlers: self.value(first, names, handlers, then),
                    lambda handlers: self.value(second, names, handlers, then),
                )
            case _:
                raise AssertionError(node)

    def condition(self, node: Node, names: dict[str, int], around: Handlers, yes: Next, no: Next) -> None:
        def either(handlers: Handlers) -> None:
            (no if self.choose(2) else yes)(handlers)

        match node:
            case ("unknown",):
                either(around)
            case ("positive", value):
                self.value(value, names, around, either)
            case ("and", left, right):
                self.condition(
                    left, names, around, lambda handlers: self.condition(right, names, handlers, yes, no), no
                )
            case ("or", left, right):
                self.condition(
                    left, names, around, yes, lambda handlers: self.condition(right, names, handlers, yes, no)
                )
            case _:
                raise AssertionError(node)

    # Effects.

    def perform(self, around: Handlers, then: Next) -> None:
        self.steps += 1
        if self.steps > 20:
            raise Stop
        if not around:
            for _ in range(self.choose(3)):
                then(())
            return
        (clause, after), *outer = around
        assert clause is not None
        resumes, performs = clause

        def resume(left: int, handlers: Handlers) -> None:
            if left == 0:
                after(handlers)
            else:
                # The rest of the computation runs again, and its value comes back to the clause.
                then(((clause, lambda later: resume(left - 1, later)), *handlers))

        if performs:
            self.perform(tuple(outer), lambda handlers: resume(resumes, handlers))
        else:
            resume(resumes, tuple(outer))


def leave_handle(handlers: Handlers) -> None:
    (_, after), *outer = handlers
    after(tuple(outer))


def problem(statements: list[Node], limit: int) -> str | None:
    """What goes wrong on some path of a program. One with more than `limit` paths gets as many random ones too."""
    choices: list[int] = []
    try:
        for _ in range(limit):
            run = Run(choices)
            run.run(statements)
            # The last question that has another answer gets the next one.
            choices = run.choices[: len(run.asked)]
            while choices and choices[-1] + 1 == run.asked[len(choices) - 1]:
                choices.pop()
            if not choices:
                return None
            choices[-1] += 1
        random = Random(limit)
        for _ in range(limit):
            Run([], random).run(statements)
    except Wrong as error:
        return str(error)
    return None
