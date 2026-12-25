"""Random functions with effects under random handler clauses, checked against a direct interpretation of the same statements."""

import random
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20-effects.sl: a suspended frame keeps the variables and the pending cleanups.
FUNCTIONS = 16
PRELUDE = """effect Ask:
    fn next(a: string) -> string:
        ...
fn parse(x: string) -> Result[string, string]:
    return x.contains('z') ? Err(`bad {x}`) : Ok(`{x}!`)
fn show(r: Result[string, string]) -> None:
    match r:
        Ok(v) => print(`ok {v}`)
        Err(e) => print(`err {e}`)
fn main() -> None:
"""


class _Failed(Exception):
    pass


class _Returned(Exception):
    pass


class _Break(Exception):
    pass


class _Continue(Exception):
    pass


class _Ended(Exception):
    """A clause returned without a resume: nothing of the computation runs any more but its cleanups."""


class _State:
    """The variables, the `finally` blocks that are pending, and a copy of both at a suspension."""

    def __init__(self, handle):
        self.values, self.pending, self.frames, self.printed = {}, [], [], []
        self.handle = handle

    def perform(self, text):
        self.frames.append((dict(self.values), list(self.pending)))
        answer = self.handle(text, self)
        self.frames.pop()  # The last `resume` of the clause continues the frame itself.
        return answer

    def release_frames(self):
        # A frame that is released runs the cleanups it was suspended in, with the values it holds.
        for values, pending in reversed(self.frames):
            self.values = values
            for cleanup in reversed(pending):
                _run(cleanup, self)


def _run(statements, state):
    for statement in statements:
        statement(state)


def _parse(text):
    if "z" in text:
        raise _Failed(f"bad {text}")
    return f"{text}!"


class _Function:
    """Build the source lines of a function next to closures that run it."""

    def __init__(self, seed, clause=False):
        self.random = random.Random(seed)
        self.clause = clause
        self.lines, self.scopes = [], [{}]
        self.count = 0
        # Names that the scope of the same depth cannot declare again.
        self.used = [set()]

    def declare(self, name=None):
        self.count += 1
        # The same few names in every block, so that most declarations hide another one.
        free = [name for name in "abc" if name not in self.used[-1]]
        name = name or (self.random.choice(free) if free else f"v{self.count}")
        self.scopes[-1][name] = self.count
        self.used[-1].add(name)
        return name, self.count

    def value(self, depth=2, effects=True):
        """Return an expression and the closure that evaluates it."""
        performs = [] if self.clause else ["perform", "perform"]
        kind = self.random.choice(["name", "name", "literal", "join", *([*performs, "try"] * effects)])
        visible = {name: key for scope in self.scopes for name, key in scope.items()}
        if kind == "name" and visible:
            name, key = self.random.choice(sorted(visible.items()))
            return name, lambda state: state.values[key]
        if kind == "literal" or depth == 0 or kind == "name":
            text = self.random.choice("mnopz")
            return f"'{text}'", lambda state: text
        source, inner = self.value(depth - 1, effects)
        if kind == "perform":
            return f"(perform Ask.next({source}))", lambda state: state.perform(inner(state))
        if kind == "try":
            return f"(try parse({source}))", lambda state: _parse(inner(state))
        other, second = self.value(0)
        return f"join({source}, {other})", lambda state: inner(state) + second(state)

    def block(self, depth, loop=False, name=None, used=()):
        self.scopes.append({})
        self.used.append(set(used))
        key = self.declare(name)[1] if name else None
        start = len(self.lines)
        body = [self.statement(depth, loop) for _ in range(self.random.randint(1, 3))]
        self.lines[start:] = [f"    {line}" for line in self.lines[start:]]
        self.scopes.pop()
        self.inner = self.used.pop()
        return body, key

    def cleanup(self, hidden):
        self.lines.append("finally:")
        source, value = self.value(effects=False)
        while source in hidden:
            source, value = self.value(depth=0)
        self.lines.append(f"    print({source})")
        return [lambda state: state.printed.append(value(state))]

    def statement(self, depth, loop):
        kinds = ["let", "let", "print", "print", "set", "set", "perform"]
        kinds += ["if", "for", "finally", "finally", "catch", "catch", "both"] * (depth > 0)
        kind = self.random.choice([*kinds, "leave"])
        if kind in {"let", "print", "set", "perform"}:
            return self.simple(kind)
        if kind == "leave":
            return self.leave(loop)
        if kind == "for":
            return self.loop(depth)
        if kind == "if":
            source, value = self.value(effects=False)
            self.lines.append(f"if {source}.contains('.'):")
            body, _ = self.block(depth - 1, loop)
            return lambda state: _run(body, state) if "." in value(state) else None
        self.lines.append("try:")
        body, _ = self.block(depth - 1, loop, used=self.used[-1])
        # Unlike another block, a `try` cannot declare a name of the block around it, before or after it.
        self.used[-1] |= self.inner
        if kind == "finally":
            return self.protect(body, self.cleanup(self.inner))
        self.lines.append("catch e:")
        hidden = self.inner
        handler, error = self.block(depth - 1, loop, "e")

        def run(state):
            try:
                _run(body, state)
            except _Failed as failure:
                state.values[error] = str(failure)
                _run(handler, state)

        return self.protect([run], self.cleanup(hidden | self.inner)) if kind == "both" else run

    def simple(self, kind):
        source, value = self.value()
        visible = {name: key for scope in self.scopes for name, key in scope.items() if name != "e"}
        if kind == "let" or kind == "set" and not visible:
            name, key = self.declare()
            self.lines.append(f"let {name}: string = {source}")
        elif kind == "set":
            name, key = self.random.choice(sorted(visible.items()))
            self.lines.append(f"{name} := {source}")
        elif kind == "print":
            self.lines.append(f"print({source})")
            return lambda state: state.printed.append(value(state))
        elif self.clause:
            self.lines.append(source)
            return lambda state: value(state) and None
        else:
            self.lines.append(f"perform Ask.next({source})")
            return lambda state: state.perform(value(state)) and None
        return lambda state: state.values.update({key: value(state)})

    def leave(self, loop):
        """Leave the block under a condition, so that what follows is still reachable."""
        source, value = self.value(effects=False)
        self.lines.append(f"if {source}.contains('!'):")
        action = self.random.choice(["break", "continue", "return"] if loop else ["return"])
        result, returned = self.value(depth=0)
        self.lines.append(f"    {action} Ok({result})" if action == "return" else f"    {action}")

        def run(state):
            if "!" in value(state):
                if action == "return":
                    raise _Returned(returned(state))
                raise _Break if action == "break" else _Continue

        return run

    def loop(self, depth):
        source, value = self.value(effects=False)
        name = self.random.choice("abc")
        self.lines.append(f"for {name} in ['i', {source}]:")
        body, key = self.block(depth - 1, True, name)

        def run(state):
            for item in ["i", value(state)]:
                state.values[key] = item
                try:
                    _run(body, state)
                except _Break:
                    break
                except _Continue:
                    pass

        return run

    @staticmethod
    def protect(body, cleanup):
        def run(state):
            state.pending.append(cleanup)
            try:
                _run(body, state)
            except _Ended:
                # The frames of the computation run this cleanup when they are released.
                state.pending.pop()
                raise
            except Exception:
                state.pending.pop()
                _run(cleanup, state)
                raise
            state.pending.pop()
            _run(cleanup, state)

        return run


def _clause(seed):
    """Return the lines of a random clause that resumes once at its end, and a function that runs it."""
    function = _Function(f"clause {seed}", clause=True)
    _, argument = function.declare("p")
    body = [function.statement(2, False) for _ in range(3)]
    source, value = function.value()

    def handle(text, computation):
        state = _State(None)
        state.values[argument], state.printed = text, computation.printed
        try:
            _run(body, state)
            return f"{value(state)}."
        except _Returned as returned:
            raise _Ended(f"ok {returned}") from None
        except _Failed as failure:
            raise _Ended(f"err {failure}") from None

    # The parameter of a clause is constant, so the clause works on a copy.
    return ["let p: string = asked", *function.lines, f"return resume `{{{source}}}.`"], handle


def _function(seed):
    """Return the lines of a random function and of its clause, and what a call of the function prints."""
    function = _Function(seed)
    _, parameter = function.declare("p")
    body = [function.statement(3, False) for _ in range(5)]
    source, value = function.value()
    clause, handle = _clause(seed)
    state = _State(handle)
    state.values[parameter] = "p"
    try:
        _run(body, state)
        result = f"ok {value(state)}"
    except _Returned as returned:
        result = f"ok {returned}"
    except _Failed as failure:
        result = f"err {failure}"
    except _Ended as ended:
        result = str(ended)
    state.release_frames()
    header = f"fn work{seed}(p: string) -> Result[string, string] & {{Ask}}:"
    lines = [header, *(f"    {line}" for line in [*function.lines, f"return Ok({source})"])]
    return lines, clause, [*state.printed, result]


def test_random_functions_print_what_their_statements_say(tmp_path: Path) -> None:
    source = [
        PRELUDE.replace("fn main", "fn join(a: string, b: string) -> string:\n    return `{a}{b}`\nfn main").rstrip()
    ]
    declarations, expected = [], []
    for seed in range(FUNCTIONS):
        lines, clause, printed = _function(seed)
        declarations += lines
        expected += [f"== {seed}", *printed]
        source += [
            f"    print('== {seed}')",
            f"    let r{seed}: Result[string, string] = handle work{seed}('p'):",
            "        effect Ask.next(asked):",
            *(f"            {line}" for line in clause),
            f"    show(r{seed})",
        ]
    run_with_asan(tmp_path, "\n".join([*source, *declarations, ""]), "\n".join([*expected, ""]))
