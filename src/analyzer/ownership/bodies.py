"""Follow the `linear` and `affine` variables of one function along each of its paths."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from src.analyzer.ownership.calls import CallMixin
from src.analyzer.ownership.facts import (
    ALIAS,
    RETURN,
    STORE,
    USE,
    Body,
    End,
    Give,
    Hold,
    Leaving,
    Loop,
    Path,
    Position,
    State,
    Try,
    binds_whole,
    bound_names,
    pattern_text,
    text_of,
)
from src.analyzer.ownership.paths import MISUSED, merged
from src.analyzer.schema import SemanticError
from src.analyzer.types import IteratorType
from src.parser.schema import ASTNode, ASTType

_SHORT_CIRCUIT = frozenset({"and", "or"})
_LITERALS = frozenset(
    {
        ASTType.ARRAY_LITERAL,
        ASTType.LIST_LITERAL,
        ASTType.TUPLE_LITERAL,
        ASTType.SET_LITERAL,
        ASTType.MAP_LITERAL,
        ASTType.MAP_ENTRY,
        ASTType.RECORD_LITERAL,
    }
)


class BodyWalker(CallMixin):
    def __init__(self, home: Any) -> None:
        super().__init__(home)
        # What each `handle` around the current point takes.
        self.handlers: list[dict[str, set[str]]] = []

    def run(self, node: ASTNode) -> list[SemanticError]:
        self.function(node.value.name, node.value.params, node.children, node)
        return self.errors

    def snapshot(self) -> State | None:
        return None if self.state is None else dict(self.state)

    def meet(self, *paths: tuple[State | None, ASTNode, str]) -> None:
        self.state = self.join([Path(*path) for path in paths])

    # Functions.

    def function(self, name: str, parameters: Iterable[Any], statements: Iterable[ASTNode], node: ASTNode) -> None:
        """Follow a function. One inside of another starts with nothing, and cannot use the variables around it."""
        outer = self.state, self.body, self.frames, self.handlers
        self.state, self.body, self.frames, self.handlers = {}, Body(name, len(self.variables)), [], []
        self.scopes.append({})
        for parameter in parameters:
            if parameter.default is not None:
                self.expression(parameter.default)
            self.scopes[-1][parameter.name] = None
        end = "at the end of this function" if name == "<handler>" else f"at the end of `{name}`"
        self.block(statements, node, end)
        self.scopes.pop()
        self.state, self.body, self.frames, self.handlers = outer

    def _function_declaration(self, node: ASTNode) -> None:
        self.scopes[-1][node.value.name] = None
        self.function(node.value.name, node.value.params, node.children, node)

    def _lambda_expression(self, node: ASTNode, position: Position = USE) -> None:
        self.function("<lambda>", node.value.params, node.children, node)

    def _decorator(self, node: ASTNode) -> None:
        self.expression(node.value)
        for child in node.children:
            self.statement(child)

    def _class_declaration(self, node: ASTNode) -> None:
        for member in node.children:
            if member.type == ASTType.CLASS_METHOD:
                self.function(member.value.fn.name, member.value.fn.params, member.children, member)
            else:
                self.function(str(node.value), (), member.children, member)

    # Statements.

    def block(
        self, statements: Iterable[ASTNode], node: ASTNode, end: str = "at the end of its block", names: Any = ()
    ) -> None:
        base = len(self.variables)
        self.scopes.append(dict.fromkeys(names))
        for statement in statements:
            if self.state is None:
                break
            self.statement(statement)
        self.close_scope(base, node, end)

    def statement(self, node: ASTNode) -> None:
        self.expression(node)

    def _variable_declaration(self, node: ASTNode) -> None:
        for child in node.children:
            self.expression(child, ALIAS)
        word = node.metadata.get("ownership")
        if word is not None:
            self.declare(node.value.name, node, word)
        else:
            self.scopes[-1][node.value.name] = None

    _constant_declaration = _variable_declaration

    def _destructuring_declaration(self, node: ASTNode) -> None:
        source, pattern = node.children[0], node.children[1]
        self.taken_apart(source)
        self.scopes[-1].update(dict.fromkeys(bound_names([pattern])))

    def _destructuring_assignment(self, node: ASTNode) -> None:
        source, pattern = node.children[0], node.children[1]
        self.taken_apart(source)
        for name in bound_names([pattern]):
            self.assign_name(name, node)

    def taken_apart(self, source: ASTNode) -> None:
        """Each name of the pattern gets a part of the source, so a tuple written here does not keep anything."""
        for part in source.children if source.type == ASTType.TUPLE_LITERAL else [source]:
            self.expression(part, ALIAS)

    def assign_name(self, name: str, node: ASTNode) -> None:
        variable = self.lookup(name)
        if variable is not None and self.use(variable, node):
            self.report(variable, node, MISUSED, f"is {variable.word} and cannot get another value")

    def _assignment_expression(self, node: ASTNode, position: Position = USE) -> None:
        target, *values = node.children
        plain = node.token is None or node.token.value in {"=", ":="}
        for value in values:
            self.expression(value, (ALIAS if target.type == ASTType.IDENTIFIER else STORE) if plain else USE)
        if target.type == ASTType.IDENTIFIER:
            self.assign_name(str(target.value), node)
        else:
            self.expression(target)

    def _unary_expression(self, node: ASTNode, position: Position = USE) -> None:
        self.expression(node.children[0])
        if (
            str(getattr(node.value, "value", node.value)) in {"++", "--"}
            and node.children[0].type == ASTType.IDENTIFIER
        ):
            self.assign_name(str(node.children[0].value), node)

    def _assert_statement(self, node: ASTNode) -> None:
        for child in node.children:
            self.expression(child)
        condition = node.children[0]
        if condition.type == ASTType.BOOLEAN_LITERAL and str(condition.value).lower() == "false":
            self.state = None  # The program stops here.

    def _return_statement(self, node: ASTNode) -> None:
        for child in node.children:
            self.expression(child, RETURN)
        self.leave(self.body, node, "when this `return` leaves the function")
        self.state = None

    def _abort_expression(self, node: ASTNode, position: Position = USE) -> None:
        for child in node.children:
            self.expression(child, ALIAS)
        self.leave(self.body, node, "when this `abort` leaves the handler")
        self.state = None

    def _yield_statement(self, node: ASTNode) -> None:
        for child in node.children:
            self.expression(child, ALIAS)
        # Whoever asks for the values can stop at any of them, and the rest of the function never runs.
        if self.state is not None:
            self.check_finished(Path(self.state, node, "at this `yield`, which can be the last one"), self.body.base)

    _yield_from_statement = _yield_statement

    # Branches.

    def _conditional_statement(self, node: ASTNode) -> None:
        paths, otherwise = [], "when no condition of this `if` is true"
        for arm in node.children:
            if arm.value is None:
                self.block(arm.children, arm)
                paths.append((self.state, arm, "when this `else` runs"))
                break
            self.expression(arm.value)
            before = self.snapshot()
            condition = text_of(arm.value)
            self.block(arm.children, arm)
            paths.append((self.state, arm, f"when {condition} is true"))
            if len(node.children) == 1:
                otherwise = f"when {condition} is false"
            self.state = before
        else:
            paths.append((self.state, node.children[-1], otherwise))
        self.meet(*paths)

    def _match_statement(self, node: ASTNode, position: Position = USE) -> None:
        subject = node.value
        self.expression(subject)
        paths = []
        for arm in node.children:
            pattern, *guard, result = arm.children
            for variable in self.passed(subject) if binds_whole(pattern) else ():
                if self.use(variable, pattern):
                    self.second_name(variable, pattern)
            self.scopes.append(dict.fromkeys(bound_names([pattern])))
            for condition in guard:
                self.expression(condition)
            # When a guard is false, the next arm starts with what the guard did.
            before = self.snapshot()
            self.expression(result, position)
            self.scopes.pop()
            text = pattern_text(pattern)
            taken = f"`{text}`" if text else "this arm"
            paths.append((self.state, arm, f"when the match takes {taken}"))
            self.state = before
        self.meet(*paths)

    _match_expression = _match_statement

    def _ternary_expression(self, node: ASTNode, position: Position = USE) -> None:
        condition, first, second = node.children
        self.expression(condition)
        before, text = self.snapshot(), text_of(condition)
        self.expression(first, position)
        after, self.state = self.state, before
        self.expression(second, position)
        self.meet((after, first, f"when {text} is true"), (self.state, second, f"when {text} is false"))

    def _coalesce_expression(self, node: ASTNode, position: Position = USE) -> None:
        first, *rest = node.children
        self.expression(first, position)
        for operand in rest:
            self.maybe(operand, position, "when the value before `??` is used")

    def maybe(self, operand: ASTNode, position: Position, otherwise: str) -> None:
        """An operand that runs only on one path."""
        before = self.snapshot()
        self.expression(operand, position)
        self.meet((self.state, operand, "when this operand runs"), (before, operand, otherwise))

    def _logical_expression(self, node: ASTNode, position: Position = USE) -> None:
        operator = operator_of(node)
        first, *rest = node.children
        self.expression(first)
        for operand in rest:
            if operator in _SHORT_CIRCUIT:
                self.maybe(operand, USE, f"when the `{operator}` does not need this operand")
            else:
                self.expression(operand)

    def _chained_comparison_expression(self, node: ASTNode, position: Position = USE) -> None:
        for index, operand in enumerate(node.children):
            if index < 2:
                self.expression(operand)
            else:
                self.maybe(operand, USE, "when the comparison before it is false")

    # Loops.

    def _loop_statement(self, node: ASTNode) -> None:
        self.loop(node, node.value if isinstance(node.value, ASTNode) else None, node.children, ())

    def _for_statement(self, node: ASTNode) -> None:
        count = len(node.value)
        source = node.children[count]
        self.expression(source)
        if self.state is None:
            return
        if isinstance(self.home.node_types.get(id(source)), IteratorType):
            # An error of the iterator returns from the function, whatever is around the loop.
            self.fail(node, "the iterator of this loop")
            self.leave(self.body, node, "when the iterator of this loop fails")
        names = [str(target.value) for target in node.value]
        self.loop(node, None, node.children[count + 1 :], names, ends=True)

    def loop(
        self,
        node: ASTNode,
        condition: ASTNode | None,
        statements: Iterable[ASTNode],
        names: Iterable[str],
        *,
        ends: bool = False,
    ) -> None:
        if self.state is None:
            return
        loop = Loop(len(self.variables))
        self.frames.append(loop)
        before = dict(self.state)
        if condition is not None:
            self.expression(condition)
        after = self.snapshot() if ends or condition is not None else None
        self.block(statements, node, names=names)
        self.frames.pop()
        turn = merged([self.state, *loop.continues]) or {}
        for variable, mark in turn.items():
            if variable in before or not variable.live:
                continue
            if isinstance(mark, End):
                self.report(variable, mark.node, MISUSED, f"is {mark.text} in a loop that can run again")
            elif (again := loop.used.get(variable)) is not None:
                self.report(
                    variable, again, MISUSED, f"cannot be used in the next turn of the loop after {mark.text}", mark
                )
        if after is not None:
            after |= {variable: mark for variable, mark in turn.items() if isinstance(mark, Hold)}
        self.meet((after, node, "when the loop ends"), *((path.state, path.node, path.when) for path in loop.breaks))

    def _break_statement(self, node: ASTNode) -> None:
        self.leave(self.innermost_loop(), node, "when this `break` runs")
        self.state = None

    def _continue_statement(self, node: ASTNode) -> None:
        self.leave(self.innermost_loop(), node, "when this `continue` runs", again=True)
        self.state = None

    def innermost_loop(self) -> Loop:
        return next(frame for frame in reversed(self.frames) if isinstance(frame, Loop))

    # Errors.

    def _try_expression(self, node: ASTNode, position: Position = USE) -> None:
        for child in node.children:
            self.expression(child, position)
        self.fail(node, "this `try`")

    def _try_statement(self, node: ASTNode) -> None:
        catches = [clause for clause in node.children if clause.type == ASTType.CATCH_CLAUSE]
        cleanup = next((clause for clause in node.children if clause.type == ASTType.FINALLY_CLAUSE), None)
        frame = Try(len(self.variables), bool(catches), cleanup is not None)
        self.frames.append(frame)
        before = self.snapshot()
        self.block(node.value, node)
        paths = [Path(self.state, node, "when the `try` block ends")]
        frame.catches = False
        if catches:
            # Without a known failure, a clause starts like the block.
            caught = self.join(frame.failures) if frame.failures else before
            for clause in catches:
                self.state = None if caught is None else dict(caught)
                self.block(clause.children, clause, names=bound_names([clause.value]))
                paths.append(Path(self.state, clause, "when an error is caught"))
            if frame.failures and not any(catches_all(clause.value) for clause in catches):
                self.leave(self.body, node, "when no `catch` takes the error", caught)
        self.state = self.join(paths)
        self.frames.pop()
        if cleanup is not None:
            self.clean(cleanup, frame.leaving)

    def clean(self, clause: ASTNode, leaving: list[Leaving]) -> None:
        """Follow a `finally` once, from every place that reaches it."""
        ended = self.state
        before = merged([ended, *(item.path.state for item in leaving)])
        if before is None:
            return
        self.state = dict(before)
        self.block(clause.children, clause)
        if self.state is None:
            return  # The program stops there.
        done = {variable: mark for variable, mark in self.state.items() if before.get(variable) is not mark}
        self.state = None if ended is None else {**ended, **done}
        for item in leaving:
            path = item.path
            item.path = Path({**(path.state or {}), **done}, path.node, path.when)
            self.travel(item)

    # Effects.

    def _handle_expression(self, node: ASTNode, position: Position = USE) -> None:
        computation, *clauses = node.children
        handler: dict[str, set[str]] = {}
        for clause in clauses:
            handler.setdefault(self.home._effect_name(clause.value[0]), set()).add(clause.value[1])
        self.handlers.append(handler)
        self.expression(computation, position)
        self.handlers.pop()
        self.release(handler)
        for clause in clauses:
            # A clause runs once for each operation, or never, like a function inside this one.
            self.scopes.append(dict.fromkeys(clause.value[2]))
            self.function("<handler>", (), clause.children, clause)
            self.scopes.pop()

    def _perform_expression(self, node: ASTNode, position: Position = USE) -> None:
        for child in node.children:
            self.expression(child)
        effect, operation = node.value
        self.hold_for(node, node.metadata.get("resolved_effect", effect), operation)

    def _resume_expression(self, node: ASTNode, position: Position = USE) -> None:
        for child in node.children:
            self.expression(child, ALIAS)
        self.hold(node, "`resume`")

    # Expressions.

    def expression(self, node: ASTNode, position: Position = USE) -> None:
        if self.state is None:
            return  # No path reaches this point.
        kind = node.type
        if kind == ASTType.IDENTIFIER:
            self.identifier(node, position)
        elif kind == ASTType.CALL_EXPRESSION:
            self.call(node, position)
        elif kind in _LITERALS:
            for child in node.children:
                self.expression(child, STORE)
        elif kind in {ASTType.CAST_EXPRESSION, ASTType.NAMED_ARGUMENT}:
            for child in node.children:
                self.expression(child, position)
        elif kind == ASTType.JUNCTION_LITERAL:
            for child in node.children:
                self.expression(child, ALIAS)
        elif kind == ASTType.AWAIT_EXPRESSION:
            self.running = node.children[0]
            self.expression(node.children[0])
        elif kind == ASTType.CUSTOM_NUMERIC_LITERAL:
            return  # Its conversion is code of another place.
        elif (visit := getattr(self, f"_{ASTType(kind).name.lower()}", None)) is not None:
            visit(node, position) if kind in _VALUES else visit(node)
        else:
            for part in (node.value, *node.children) if isinstance(node.value, ASTNode) else node.children:
                self.expression(part)
        if "performed_effects" in node.metadata:
            self.performed(node)

    def identifier(self, node: ASTNode, position: Position) -> None:
        variable = self.lookup(str(node.value))
        if variable is None:
            return
        if isinstance(position, Give):
            self.finish(variable, node, position.text)
        elif self.use(variable, node) and position == ALIAS:
            self.second_name(variable, node)

    def second_name(self, variable: Any, node: ASTNode) -> None:
        self.report(variable, node, MISUSED, f"is {variable.word} and cannot have a second name")


# Nodes whose visit needs to know what happens to their value.
_VALUES = frozenset(
    {
        ASTType.CLASS_MEMBER_ACCESS,
        ASTType.SAFE_MEMBER_EXPRESSION,
        ASTType.PIPE_EXPRESSION,
        ASTType.LAMBDA_EXPRESSION,
        ASTType.ASSIGNMENT_EXPRESSION,
        ASTType.UNARY_EXPRESSION,
        ASTType.ABORT_EXPRESSION,
        ASTType.MATCH_STATEMENT,
        ASTType.MATCH_EXPRESSION,
        ASTType.TERNARY_EXPRESSION,
        ASTType.COALESCE_EXPRESSION,
        ASTType.LOGICAL_EXPRESSION,
        ASTType.CHAINED_COMPARISON_EXPRESSION,
        ASTType.TRY_EXPRESSION,
        ASTType.HANDLE_EXPRESSION,
        ASTType.PERFORM_EXPRESSION,
        ASTType.RESUME_EXPRESSION,
    }
)


def operator_of(node: ASTNode) -> str:
    operator = node.value[1] if isinstance(node.value, list) else node.value
    return str(getattr(operator, "value", operator)).lower()


def catches_all(pattern: ASTNode | None) -> bool:
    """Whether a `catch` takes every error."""
    if pattern is None or pattern.type in {ASTType.IDENTIFIER, ASTType.IDENTIFIER_PATTERN, ASTType.WILDCARD_PATTERN}:
        return True
    if pattern.type in {ASTType.BINDING_PATTERN, ASTType.OR_PATTERN}:
        return any(catches_all(part) for part in pattern.children)
    return pattern.type == ASTType.RESULT_PATTERN and pattern.value == "Err" and catches_all(pattern.children[0])


__all__ = ["BodyWalker"]
