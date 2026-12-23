"""How the state of the variables moves along the paths of a function, and what is wrong with it."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from src.analyzer.ownership.facts import Body, End, Hold, Leaving, Loop, Path, State, Try, Variable
from src.analyzer.ownership.marks import finishers
from src.analyzer.schema import SemanticError
from src.analyzer.types import TypeParameterType
from src.parser.schema import ASTNode

NOT_FINISHED = "E0394"
MISUSED = "E0395"


class PathMixin:
    home: Any

    def __init__(self, home: Any) -> None:
        self.home = home
        self.errors: list[SemanticError] = []
        self.state: State | None = {}
        self.body = Body("", 0)
        # The loops and `try` statements around the current point of the function.
        self.frames: list[Loop | Try] = []
        # The variables in scope, the outermost first, and what each name means in each block.
        self.variables: list[Variable] = []
        self.scopes: list[dict[str, Variable | None]] = []

    # Names.

    def lookup(self, name: str) -> Variable | None:
        return next((scope[name] for scope in reversed(self.scopes) if name in scope), None)

    def declare(self, name: str, node: ASTNode, word: str) -> None:
        symbol = node.metadata["declared_symbol"]
        variable = Variable(name, word, node, symbol, self.body, len(self.variables))
        self.variables.append(variable)
        self.scopes[-1][name] = variable

    def close_scope(self, base: int, node: ASTNode, end: str) -> None:
        """End a block: a `linear` variable of it must be finished by now."""
        self.scopes.pop()
        if self.state is not None:
            self.check_finished(Path(self.state, node, end), base, at_declaration=True)
        for variable in self.variables[base:]:
            variable.live = False
            if self.state is not None:
                self.state.pop(variable, None)
        del self.variables[base:]

    # Uses.

    def use(self, variable: Variable, node: ASTNode) -> bool:
        """Check that a variable can be used here, and tell whether it can."""
        if not variable.live or self.state is None:
            return False
        if variable.body is not self.body:
            self.report(
                variable,
                node,
                MISUSED,
                f"is {variable.word} and cannot be used in a function or a handler inside this one",
            )
            return False
        mark = self.state.get(variable)
        if isinstance(mark, End):
            self.report(variable, node, MISUSED, f"was {mark.text} above", mark)
            return False
        if isinstance(mark, Hold):
            self.report(variable, node, MISUSED, f"cannot be used after {mark.text}", mark)
            return False
        for frame in reversed(self.frames):
            if isinstance(frame, Loop) and variable.index < frame.base:
                if variable in frame.used:
                    break
                frame.used[variable] = node
        return True

    def finish(self, variable: Variable, node: ASTNode, text: str) -> None:
        if self.use(variable, node) and self.state is not None:
            self.state[variable] = End(node, text)

    def hold(self, node: ASTNode, text: str, handler: object = None) -> None:
        """The code after this point can run twice, or never."""
        if self.state is None:
            return
        for variable in self.variables[self.body.base :]:
            if not variable.live or variable in self.state:
                continue
            if variable.word == "linear" and handler is None:
                self.report(variable, node, NOT_FINISHED, f"is not finished before {text}", Hold(node, text))
            else:
                self.state[variable] = Hold(node, text, handler)

    def release(self, handler: object) -> None:
        """A `handle` took the effect: the code after it runs once."""
        if self.state is not None:
            held = [item for item, mark in self.state.items() if isinstance(mark, Hold) and mark.handler is handler]
            for variable in held:
                del self.state[variable]

    # Paths.

    def join(self, paths: Sequence[Path]) -> State | None:
        """The state where paths meet. The paths of a `linear` variable must agree."""
        result = merged(path.state for path in paths)
        reached = [(path, path.state) for path in paths if path.state is not None]
        for variable in differences([state for _, state in reached]):
            mark = (result or {})[variable]
            if variable.word == "linear" and variable.live and isinstance(mark, End):
                open_paths = (path for path, state in reached if not isinstance(state.get(variable), End))
                if (path := next(open_paths, None)) is not None:
                    self.not_finished(variable, path, mark)
        return result

    def check_finished(self, path: Path, base: int, *, at_declaration: bool = False) -> None:
        """Every `linear` variable from an index on must be finished on this path."""
        for variable in self.variables[base:]:
            if variable.word == "linear" and variable.live and not isinstance((path.state or {}).get(variable), End):
                node = variable.node if at_declaration else path.node
                self.not_finished(variable, Path(path.state, node, path.when))

    def leave(
        self, target: Body | Loop | Try, node: ASTNode, when: str, state: State | None = None, *, again: bool = False
    ) -> None:
        """Go from here to the end of a function or a loop, or to the `catch` clauses of a `try`."""
        state = self.state if state is None else state
        if state is not None:
            self.travel(Leaving(target, Path(dict(state), node, when), again))

    def travel(self, leaving: Leaving) -> None:
        target = leaving.target
        for frame in reversed(self.frames):
            if frame is target:
                break
            if isinstance(frame, Try) and frame.cleans:
                # The `finally` can finish only what was declared before the statement.
                self.check_finished(leaving.path, frame.base)
                frame.leaving.append(leaving)
                return
        self.check_finished(leaving.path, target.base)
        if isinstance(target, Try):
            target.failures.append(leaving.path)
        elif isinstance(target, Loop):
            if leaving.is_continue:
                target.continues.append(leaving.path.state or {})
            else:
                target.breaks.append(leaving.path)

    def fail(self, node: ASTNode, cause: str) -> None:
        """An error leaves this expression, for the nearest `catch` or for the caller."""
        catcher = next((item for item in reversed(self.frames) if isinstance(item, Try) and item.catches), None)
        if catcher is not None:
            self.leave(catcher, node, f"when {cause} fails")
        else:
            self.leave(self.body, node, f"when {cause} leaves the function")

    # Errors.

    def not_finished(self, variable: Variable, path: Path, end: End | None = None) -> None:
        self.report(variable, path.node, NOT_FINISHED, f"is not finished {path.when}", end)

    def report(
        self, variable: Variable, node: ASTNode, code: str, problem: str, mark: End | Hold | None = None
    ) -> None:
        variable.live = False
        # A clause such as `catch` has no token of its own.
        while node.token is None and (parts := [part for part in node.children if isinstance(part, ASTNode)]):
            node = parts[0]
        note = f"`{variable.name}` is declared {_line(variable.node)}"
        if isinstance(mark, End):
            note += f" and {mark.text} {_line(mark.node)}"
        elif isinstance(mark, Hold) and code == MISUSED:
            note += f". A handler can run the code after the call {_line(mark.node)} twice, or never"
        elif isinstance(mark, Hold):
            note += ". A handler can run the code after this call twice, or never"
        self.error(node, code, f"`{variable.name}` {problem}", note, self.advice(variable, code))

    def advice(self, variable: Variable, code: str) -> str | None:
        if code != NOT_FINISHED:
            return None
        names = [f"`{name}`" for name in finishers(self.home, variable.symbol.type)]
        if names:
            listed = " or ".join(filter(None, (", ".join(names[:-1]), names[-1])))
            return f"Call {listed}, return it, or store it in another value"
        if isinstance(variable.symbol.type, TypeParameterType):
            return "Call a method or a function with @finishes, return it, or store it in another value"
        return (
            f"{variable.symbol.type} has no method marked with @finishes: return the value or store it in another value"
        )

    def error(self, node: ASTNode, code: str, message: str, note: str | None = None, help: str | None = None) -> None:
        try:
            self.home._raise_error(message, node, code=code, note=note, help=help)
        except SemanticError as error:
            self.errors.append(error)


def merged(states: Iterable[State | None]) -> State | None:
    """The marks of every path, without a check that they agree."""
    reached = [state for state in states if state is not None]
    if not reached:
        return None
    result = dict(reached[0])
    for variable in differences(reached):
        marks = [state[variable] for state in reached if variable in state]
        result[variable] = next((mark for mark in marks if isinstance(mark, End)), marks[0])
    return result


def differences(states: Sequence[State]) -> dict[Variable, None]:
    """The variables whose marks are not the same in every state, in a fixed order.

    Most paths change few variables, so the sets find those without a Python step for each variable in scope.
    """
    first = states[0].items() if states else ()
    changed = {variable for state in states[1:] for variable, _ in first ^ state.items()}  # type: ignore[operator]
    return dict.fromkeys(sorted(changed, key=lambda variable: variable.index))


def _line(node: ASTNode) -> str:
    return f"on line {node.token.line}" if node.token is not None else "here"
