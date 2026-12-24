"""Reject a constructor that lets code see a field before the field has a value.

The check needs every class of the program, since a method that a constructor calls can be the one of a subclass in
another module. It follows the construction of each class: the initializers of its fields, the constructors that
`super(...)` runs, and then its own body, with the fields that have a value at each point.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Any

from src.analyzer.schema import SemanticError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol
from src.analyzer.types import OptionType
from src.analyzer.walk import RECEIVERS, executed_nodes
from src.parser.schema import ASTNode, ASTType

# The names of the fields that have a value, or None where no code can arrive.
State = frozenset[str] | None

_CONDITIONAL_REST = {
    ASTType.CHAINED_COMPARISON_EXPRESSION,
    ASTType.COALESCE_EXPRESSION,
    ASTType.HANDLE_EXPRESSION,
    ASTType.LOGICAL_EXPRESSION,
    ASTType.SAFE_MEMBER_EXPRESSION,
}
_NESTED_CODE = {ASTType.FUNCTION_DECLARATION, ASTType.LAMBDA_EXPRESSION}


@dataclass(frozen=True, slots=True)
class _Problem:
    """A use of a field, or of the whole object, that a constructor can reach too early."""

    field: str
    node: ASTNode
    # What the code does, and the method that does it; "" in the constructor itself.
    action: str
    method: str = ""
    # The first method that the constructor calls, when that one calls `method`.
    called: str = ""


@dataclass(frozen=True, slots=True)
class _Site:
    """A statement of a constructor, or the initializer of a field."""

    node: ASTNode
    owner: ClassSymbol
    field: str = ""


def _join(*states: State) -> State:
    known = [state for state in states if state is not None]
    return frozenset.intersection(*known) if known else None


def _names_receiver(node: ASTNode) -> bool:
    return any(
        item.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS} and item.value in {"self", "super"}
        for item in executed_nodes([node])
    )


def _starts_with_super(body: list[ASTNode]) -> bool:
    first = next((node for node in body if node.type != ASTType.NEWLINE), None)
    return first is not None and first.type == ASTType.CALL_EXPRESSION and first.value == "super"


class _Construction:
    """Follow the construction of one object, whose class decides which methods run."""

    def __init__(self, symbol: ClassSymbol) -> None:
        self.symbol = symbol
        self.order = [owner for name in symbol.mro or (symbol.name,) if (owner := symbol.owner(name)) is not None]
        # Each field, and the class whose declaration counts; the fields of a base are first.
        self.fields: dict[str, ClassSymbol] = {}
        for owner in reversed(self.order):
            self.fields.update(dict.fromkeys(owner.attributes, owner))
        self.found: list[tuple[_Site, _Problem]] = []
        self._site: _Site | None = None
        self._owner = symbol
        self._method = ""
        self._executed: set[int] = set()
        self._exits: list[State] = []
        # What each method can do with the fields that have a value, by both.
        self._methods: dict[tuple[int, State], _Problem | None] = {}

    def follow(self) -> list[tuple[_Site, _Problem]]:
        state = self._initializers()
        if state is not None and not self._complete(state):
            self._constructor(0, state)
        return self.found

    def _complete(self, state: State) -> bool:
        return state is None or self.fields.keys() <= state

    def _initializers(self) -> State:
        """Every initializer runs before the constructors, those of a base first."""
        state: State = frozenset()
        for name, owner in self.fields.items():
            field = owner.attributes[name]
            member = next(
                (
                    member
                    for member in getattr(owner.declaration, "children", ())
                    if member.type == ASTType.CLASS_ATTRIBUTE and member.value.name == name
                ),
                None,
            )
            if field.is_initialized and member is not None:
                self._owner, self._site = owner, _Site(member, owner, name)
                state = self._run_all(member.children, state)
            if state is not None and (field.is_initialized or isinstance(field.type, OptionType)):
                state |= {name}
        return state

    def _constructor(self, index: int, state: State) -> State:
        """Run the constructor of a class of the resolution order, and those that it leaves to `super`."""
        if index in self._executed:
            return state
        self._executed.add(index)
        owner = self.order[index]
        constructor = owner.methods.get("new")
        if constructor is None or constructor.declaration is None:
            return state if index else self._constructors_after(index, state)
        body = constructor.declaration.children
        saved = self._owner, self._site, self._exits
        self._owner, self._exits = owner, []
        if index == 0 and not _starts_with_super(body):
            state = self._constructors_after(index, state)
            self._owner = owner
        for statement in body:
            self._site = _Site(statement, owner)
            state = self._run(statement, state)
        state = _join(state, *self._exits)
        self._owner, self._site, self._exits = saved
        return state

    def _constructors_after(self, index: int, state: State) -> State:
        for following in range(index + 1, len(self.order)):
            state = self._constructor(following, state)
        return state

    # Code.

    def _run_all(self, nodes: Iterable[Any], state: State) -> State:
        for node in nodes:
            state = self._run(node, state)
        return state

    def _run(self, node: Any, state: State) -> State:
        """Evaluate a node where the fields of `state` have a value, and return those that have one after it."""
        if isinstance(node, (list, tuple)):
            return self._run_all(node, state)
        if not isinstance(node, ASTNode) or state is None:
            return state
        if visit := getattr(self, f"_run_{ASTType(node.type).name.lower()}", None):
            return visit(node, state)
        if node.type in _NESTED_CODE:
            if _names_receiver(node):
                self._use(node, state, "captures")
            return state
        receivers = [node.metadata.get(key) for key in RECEIVERS]
        if node.type in _CONDITIONAL_REST:
            rest: list[Any] = [*filter(None, receivers), node.value, *node.children]
            first = rest.pop(0)
            while rest and not isinstance(first, ASTNode):
                first = rest.pop(0)
            state = self._run(first, state)
            for part in rest:
                self._run(part, state)
            return state
        return self._run_all((*receivers, node.value, *node.children), state)

    def _run_identifier(self, node: ASTNode, state: State) -> State:
        if node.value == "self":
            self._use(node, state, "uses")
        return state

    def _run_type_test(self, node: ASTNode, state: State) -> State:
        return state if node.children[0].value == "self" else self._run_all(node.children, state)

    def _run_class_member_access(self, node: ASTNode, state: State) -> State:
        if node.value not in {"self", "super"} or not node.children:
            return self._run_all((*(node.metadata.get(key) for key in RECEIVERS), *node.children), state)
        member = node.children[0]
        name = str(member.value)
        state = self._run_all(member.children, state) if member.type == ASTType.CALL_EXPRESSION else state
        after = self.order[self.order.index(self._owner) + 1 :] if node.value == "super" else self.order
        method = next((owner for owner in after if name in owner.methods), None)
        if method is not None:
            if member.type == ASTType.CALL_EXPRESSION:
                self._call(method, method.methods[name], node, state)
            elif not method.methods[name].is_static:
                self._use(node, state, "uses")
        elif name in self.fields and state is not None and name not in state:
            self._report(_Problem(name, node, "reads", self._method), node)
        return state if member.type == ASTType.CALL_EXPRESSION else self._run_all(member.children, state)

    def _run_assignment_expression(self, node: ASTNode, state: State) -> State:
        target, *values = node.children
        state = self._run_all(values, state)
        direct = target.type == ASTType.CLASS_MEMBER_ACCESS and target.value == "self" and target.children
        if not direct or target.children[0].children or target.children[0].type == ASTType.CALL_EXPRESSION:
            return self._run(target, state)
        name = str(target.children[0].value)
        if state is None or name not in self.fields:
            return state
        if self._method and name not in state:
            # `:=` releases the value that the field had.
            self._report(_Problem(name, node, "replaces", self._method), node)
        return state | {name}

    def _run_call_expression(self, node: ASTNode, state: State) -> State:
        state = self._run_all((*(node.metadata.get(key) for key in RECEIVERS), *node.children), state)
        if node.value == "super" and not self._method:
            saved = self._site, self._owner
            state = self._constructors_after(self.order.index(self._owner), state)
            self._site, self._owner = saved
        return state

    def _run_return_statement(self, node: ASTNode, state: State) -> State:
        # `return self` ends a constructor; the caller of `super(...)` does not get the object.
        own = not self._method and all(child.value == "self" for child in node.children)
        self._exits.append(state if own else self._run_all(node.children, state))
        return None

    def _run_abort_expression(self, node: ASTNode, state: State) -> State:
        self._run_all(node.children, state)
        return None

    def _run_break_statement(self, node: ASTNode, state: State) -> State:
        return None

    _run_continue_statement = _run_break_statement

    # Branches.

    def _run_conditional_statement(self, node: ASTNode, state: State) -> State:
        ends = []
        for branch in node.children:
            state = self._run(branch.value, state)
            ends.append(self._run_all(branch.children, state))
        if not any(branch.type == ASTType.ELSE_STATEMENT for branch in node.children):
            ends.append(state)
        return _join(*ends)

    def _run_ternary_expression(self, node: ASTNode, state: State) -> State:
        condition, *arms = node.children
        state = self._run(condition, state)
        return _join(*(self._run(arm, state) for arm in arms))

    def _run_match_statement(self, node: ASTNode, state: State) -> State:
        subject = node.value
        state = self._subject(subject, [arm.children[0] for arm in node.children], state)
        return _join(*(self._run_all(arm.children[1:], state) for arm in node.children))

    _run_match_expression = _run_match_statement

    def _run_destructuring_declaration(self, node: ASTNode, state: State) -> State:
        return self._subject(node.children[0], [node.children[1]], state)

    _run_destructuring_assignment = _run_destructuring_declaration

    def _subject(self, subject: Any, patterns: list[ASTNode], state: State) -> State:
        """A class pattern on the object itself reads only the fields that it names."""
        reads_fields = all(pattern.metadata.get("class_pattern") for pattern in patterns)
        if not (isinstance(subject, ASTNode) and subject.type == ASTType.IDENTIFIER and subject.value == "self"):
            return self._run(subject, state)
        if not reads_fields:
            return self._run_identifier(subject, state)
        for field in (field for pattern in patterns for field in pattern.children):
            if state is not None and field.value in self.fields and field.value not in state:
                self._report(_Problem(str(field.value), field, "reads", self._method), field)
        return state

    def _run_loop_statement(self, node: ASTNode, state: State) -> State:
        # The body can run no time, so what it sets does not count after it.
        state = self._run(node.value, state)
        self._run_all(node.children, state)
        return state

    def _run_for_statement(self, node: ASTNode, state: State) -> State:
        names = len(node.value) if isinstance(node.value, list) else 0
        state = self._run(node.children[names], state)
        self._run_all(node.children[names + 1 :], state)
        return state

    def _run_try_statement(self, node: ASTNode, state: State) -> State:
        ends = [self._run(node.value, state)]
        ends += [self._run_all(child.children, state) for child in node.children if child.type == ASTType.CATCH_CLAUSE]
        end = _join(*ends)
        for child in node.children:
            if child.type == ASTType.FINALLY_CLAUSE:
                after = self._run_all(child.children, state)
                end = end | after if end is not None and after is not None else None
        return end

    # Methods.

    def _call(self, owner: ClassSymbol, method: FunctionSymbol, node: ASTNode, state: State) -> None:
        declaration = method.declaration
        if self._complete(state) or method.is_static or declaration is None:
            return
        key = id(method), state
        if key not in self._methods:
            self._methods[key] = None  # A method that calls itself adds nothing.
            saved = self._owner, self._method, self._exits, self.found
            self._owner, self._method, self._exits, self.found = owner, method.name, [], []
            self._run_all(declaration.children, state)
            problem = self.found[0][1] if self.found else None
            self._owner, self._method, self._exits, self.found = saved
            self._methods[key] = problem
        problem = self._methods[key]
        if problem is not None:
            called = method.name if problem.method != method.name else ""
            self._report(_Problem(problem.field, problem.node, problem.action, problem.method, called), node)

    def _use(self, node: ASTNode, state: State, action: str) -> None:
        if state is not None and not self._complete(state):
            missing = next(name for name in self.fields if name not in state)
            self._report(_Problem(missing, node, action, self._method), node)

    def _report(self, problem: _Problem, at: ASTNode) -> None:
        assert self._site is not None
        site = self._site if self._method else replace(self._site, node=at)
        self.found.append((site, problem))


def _described(problem: _Problem, owner: str) -> str:
    """What a method, or the constructor, does too early."""
    if problem.action in {"reads", "replaces"}:
        return f"{problem.action} field '{problem.field}'{owner} before it has a value"
    action = "captures `self`" if problem.action == "captures" else "uses `self` as a value"
    return f"{action} before field '{problem.field}'{owner} has one"


def _error(symbol: ClassSymbol, site: _Site, problem: _Problem) -> SemanticError:
    own = site.owner is symbol
    message = f"The initializer of '{site.field}'" if site.field else f"The constructor of '{site.owner.name}'"
    if problem.called:
        message += f" calls '{problem.called}', which reaches '{problem.method}', which"
    elif problem.method:
        message += f" calls '{problem.method}', which"
    message += f" {_described(problem, '' if own else f" of '{symbol.name}'")}"
    node = site.node
    if site.field and own:
        help = f"Set '{site.field}' in the constructor, after '{problem.field}'"
    elif own:
        help = f"Set '{problem.field}' before this, or give it an initializer"
    else:
        help = (
            f"Give '{problem.field}' an initializer: the constructors of the bases run before that of '{symbol.name}'"
        )
        if site.field:
            help = f"The initializers of the bases run first, so set '{site.field}' in a constructor"
        node = _super_call(symbol) or symbol.declaration
    needs = problem.node.token if problem.method or not own else None
    return SemanticError(
        message,
        line=node.token.line if node.token else None,
        column=node.token.column if node.token else None,
        code="E0367",
        note=f"The use of `self` is on line {needs.line}" if needs is not None else None,
        help=help,
    )


def _super_call(symbol: ClassSymbol) -> ASTNode | None:
    """The `super(...)` that the source of a class has."""
    constructor = symbol.methods.get("new")
    if constructor is None or constructor.declaration is None:
        return None
    body = constructor.declaration.children
    if constructor.declaration.metadata.get("implicit_constructor") or not _starts_with_super(body):
        return None
    return next(node for node in body if node.type != ASTType.NEWLINE)


def unset_field_errors(classes: Mapping[str, Iterable[ClassSymbol]]) -> Iterator[tuple[str, list[SemanticError]]]:
    """Return the errors of each module, given the classes that it declares."""
    modules = {id(symbol): name for name, symbols in classes.items() for symbol in symbols}
    ordered = sorted((symbol for symbols in classes.values() for symbol in symbols), key=lambda item: len(item.mro))
    # A subclass runs the constructors of its bases too, whose own errors are reported once.
    seen: set[tuple[int, int]] = set()
    errors: dict[str, list[SemanticError]] = {name: [] for name in classes}
    for symbol in ordered:
        reported: set[int] = set()
        for site, problem in _Construction(symbol).follow():
            key = id(site.node), id(problem.node)
            if key not in seen and id(site.node) not in reported:
                errors[modules[id(symbol)]].append(_error(symbol, site, problem))
                reported.add(id(site.node))
            seen.add(key)
    yield from ((name, found) for name, found in errors.items() if found)


__all__ = ["unset_field_errors"]
