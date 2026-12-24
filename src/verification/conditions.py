"""Turn a function into the conditions that have to hold wherever it can stop the program.

The body is followed once, from its first statement to its last. A value gets the name of its term, a branch merges the
values that it changes, and every check of the program becomes an obligation, and a fact for what comes after it: a check
that fails stops the program, so nothing after it runs. What has no exact translation raises `NotModelled`.
"""

from __future__ import annotations

from ast import literal_eval
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import reduce
from typing import Any

from src.analyzer.contracts.names import body_name, shown
from src.analyzer.symbols import VariableSymbol, source_names
from src.analyzer.types import BOOL, BYTE, INT8, INT32, INT64, NONE, OptionType, SemanticType
from src.lexer import TokenKeyword, TokenOperator
from src.lexer.scanners import decode_integer_literal
from src.parser.schema import ASTNode, ASTType
from src.verification.loops import Loop, LoopsMixin
from src.verification.program import NotModelled, Program, Subject
from src.verification.script import (
    COMPARISONS,
    OPERATORS,
    WIDTHS,
    Check,
    Script,
    Term,
    Value,
    boolean,
    constant,
    limits,
)
from src.verification.sums import SumsMixin, is_sum

# The text and the node of an obligation, which stay the same when the function is followed again.
Key = tuple[int, str]
NO_KEY: Key = (0, "")
# Enough for a long function, and a bound for calls that repeat their work in each other.
MOST_STEPS = 20_000
_NAMES: dict[object, str] = {
    ASTType.FUNCTION_DECLARATION: "a function inside another one",
    ASTType.LAMBDA_EXPRESSION: "a lambda",
    ASTType.DESTRUCTURING_DECLARATION: "destructuring",
    ASTType.DESTRUCTURING_ASSIGNMENT: "destructuring",
    ASTType.TRY_STATEMENT: "`try`",
    ASTType.TRY_EXPRESSION: "`try`",
    ASTType.RECORD_LITERAL: "a record",
    ASTType.CLASS_MEMBER_ACCESS: "a member",
    ASTType.PERFORM_EXPRESSION: "an effect",
    ASTType.HANDLE_EXPRESSION: "an effect",
    ASTType.UNSAFE_BLOCK: "`unsafe`",
    ASTType.PIPE_EXPRESSION: "a pipe",
}
_WIDER: dict[SemanticType, set[SemanticType]] = {
    BYTE: {INT32, INT64},
    INT8: {INT32, INT64},
    INT32: {INT64},
    INT64: set(),
}


@dataclass(frozen=True, slots=True)
class CallShown:
    """A call that is known by its contract only, for the counterexample."""

    name: str
    arguments: tuple[Term, ...]
    result: Term
    path: str


@dataclass(slots=True)
class Obligation:
    """What must hold where the program gets to `node`, given the first `facts` lines of the script."""

    text: str
    node: ASTNode
    goal: str
    path: str
    facts: int
    calls: int
    # The assumptions of a function or of a call, which must not contradict each other: no goal has to hold.
    is_consistency: bool = False
    before: int = 0
    place: str | None = None
    message: str | None = None
    # The variables of the loops before it, and whether it is inside of one.
    states: tuple[tuple[str, Term], ...] = ()
    in_loop: bool = False
    key: Key = NO_KEY


@dataclass(slots=True)
class Conditions:
    script: Script
    obligations: list[Obligation]
    parameters: list[tuple[str, Term]]
    calls: list[CallShown]
    partial: bool
    # The operations of the function itself that can stop it, with what must hold so that they do not.
    traps: dict[Key, tuple[ASTNode, set[Key]]]


@dataclass(slots=True)
class _Frame:
    """The names of one call. A name leads to a cell, and the cells of all frames have their values together."""

    types: dict[int, SemanticType]
    returns: SemanticType
    scopes: list[dict[str, int]] = field(default_factory=lambda: [{}])
    results: list[tuple[str, Term | None]] = field(default_factory=list)
    loops: list[Loop] = field(default_factory=list)


def _is_contract(node: ASTNode, *kinds: str) -> bool:
    clause = node.metadata.get("contract") if node.type == ASTType.ASSERT_STATEMENT else None
    return clause is not None and clause.value in kinds


_BEFORE = ("requires", "where", "invariant")


class _Follower(LoopsMixin, SumsMixin):
    def __init__(self, program: Program, refused: frozenset[Key] = frozenset()) -> None:
        self.program = program
        # The obligations without a proof that must not count as facts.
        self.refused = refused
        self.traps: dict[Key, tuple[ASTNode, set[Key]]] = {}
        self.script = Script()
        self.obligations: list[Obligation] = []
        self.parameters: list[tuple[str, Term]] = []
        self.calls: list[CallShown] = []
        self.path = "true"
        self.cells: dict[int, Term] = {}
        # The declared type of a cell whose type has a condition.
        self.kinds: dict[int, SemanticType] = {}
        # What the variables of the loops so far had before the test that was followed, by their names.
        self.states: dict[str, Term] = {}
        # How many loops were followed, and how many are around the followed code.
        self.loops = 0
        self.inside = 0
        # Whether a loop has nothing that shows that it ends.
        self.partial = False
        self.frame: _Frame
        self._cell = 0
        self._steps = 0
        # Set while a clause that the program already checked is read: it holds, and nothing in it stopped.
        self._trusting = False
        # The call of the verified function in which the followed code runs.
        self._site: ASTNode | None = None
        self._open: list[ASTNode] = []
        self._results: dict[tuple[int, tuple[Term, ...]], Term | None] = {}

    # Facts and obligations.

    def _assume(self, goal: str) -> None:
        if goal != "true":
            self.script.add_fact(goal if self.path == "true" else f"(=> {self.path} {goal})")

    def _oblige(self, goal: str, text: str, node: ASTNode, message: str | None = None, trap: str = "") -> None:
        key = id(node), text
        if trap and not self._trusting and self._site is None and (not self._open or self._is_own(self._open[-1])):
            self.traps.setdefault((id(node), trap), (node, set()))[1].add(key)
        if not self._trusting and goal != "true":
            place = None
            if self._site is not None and node is not self._site:
                name = shown(self._open[-1].value.name) if self._open else ""
                place = f"in '{name}', at {node.token.filename}:{node.token.line}" if node.token else None
                node = self._site
            self.obligations.append(
                Obligation(
                    text,
                    node,
                    goal,
                    self.path,
                    len(self.script.lines),
                    len(self.calls),
                    place=place,
                    message=message,
                    states=tuple(self.states.items()),
                    in_loop=self.inside > 0,
                    key=key,
                )
            )
        if key not in self.refused:
            self._assume(goal)

    def _require(self, checks: list[Check], node: ASTNode) -> None:
        for check in checks:
            self._oblige(check.goal, check.text, node, trap=check.trap)

    def _check_consistency(self, text: str, node: ASTNode, before: int) -> None:
        """Ask whether the facts since `before` can hold, because everything follows from a contradiction."""
        if not self._trusting and any(line.startswith("(assert") for line in self.script.lines[before:]):
            self.obligations.append(
                Obligation(
                    text,
                    node if self._site is None else self._site,
                    "true",
                    self.path,
                    len(self.script.lines),
                    len(self.calls),
                    is_consistency=True,
                    before=before,
                )
            )

    # The verified function.

    def follow(self, module: str, subject: Subject) -> None:
        node = subject.node
        if subject.symbol is None and node.type != ASTType.MAIN_DECLARATION:
            raise NotModelled(subject.reason, node)
        if subject.symbol is None:
            self.frame = _Frame(self.program.main_types(module), NONE)
            self._statements(node.children)
            return
        if self.program.calls_itself(node):
            raise NotModelled("it calls itself", node)
        kinds = subject.symbol.type.parameters  # type: ignore[attr-defined]
        values = []
        start = len(self.script.lines)
        for parameter, kind in zip(node.value.params, kinds, strict=True):
            self._modelled(kind, node)
            value = self._declared(kind)
            values.append(value)
            self.parameters.append((parameter.name, value))
        self._open.append(node)
        self._enter(node, subject.symbol, values)
        clause = next((child for child in node.children if _is_contract(child, *_BEFORE)), node)
        waiting = True
        for child in node.children:
            if _is_contract(child, *_BEFORE):
                # The clause itself must not stop, and what it says holds from here.
                self._assume(self._boolean(child.children[0]))
                continue
            if waiting:
                self._check_consistency(f"the assumptions of '{subject.name}'", clause, start)
                waiting = False
            if _is_contract(child, "ensures"):
                self._clause(child, child)
            else:
                self._statement(child)

    def _enter(self, declaration: ASTNode, symbol: Any, arguments: list[Term]) -> None:
        returns = symbol.type.returns
        self.frame = _Frame(self.program.types(declaration), returns.wide or returns)
        for parameter, value, kind in zip(declaration.value.params, arguments, symbol.type.parameters, strict=True):
            self._declare(parameter.name, value, kind)

    def _clause(self, node: ASTNode, site: ASTNode) -> None:
        clause = node.metadata["contract"]
        goal = self._boolean(node.children[0])
        text = f"`{clause.metadata['source_text']}`"
        self._oblige(goal, text, site, clause.metadata.get("message"))

    def _assume_refinement(self, kind: SemanticType, value: Term) -> None:
        if kind.wide is None:
            return
        trusting, self._trusting = self._trusting, True
        for check in kind.symbol.checks:  # type: ignore[attr-defined]
            if not self.program.follows(check):
                raise NotModelled(f"the condition of {source_names(str(kind))}")
            result = self._inline(check.declaration, check, [value])
            assert isinstance(result, Value)
            self._assume(result.term)
        self._trusting = trusting

    # Names.

    def _declare(self, name: str, value: Term, kind: SemanticType | None = None) -> None:
        self._cell += 1
        if kind is not None and kind.wide is not None:
            self.kinds[self._cell] = kind
        self.cells[self._cell] = value
        self.frame.scopes[-1][name] = self._cell

    def _find(self, name: str) -> int | None:
        return next((scope[name] for scope in reversed(self.frame.scopes) if name in scope), None)

    def _kind(self, node: ASTNode) -> SemanticType:
        kind = self.frame.types.get(id(node))
        if kind is None:
            raise NotModelled(self._name(node), node)
        return self._modelled(kind, node)

    @staticmethod
    def _modelled(kind: SemanticType, node: ASTNode) -> SemanticType:
        kind = kind.wide or kind
        if kind != BOOL and kind not in WIDTHS and not is_sum(kind):
            raise NotModelled(f"a value of type {source_names(str(kind))}", node)
        return kind

    @staticmethod
    def _name(node: ASTNode) -> str:
        return _NAMES.get(node.type, "code that has no exact translation")

    # Statements.

    def _statements(self, statements: list[ASTNode]) -> None:
        self.frame.scopes.append({})
        for statement in statements:
            if self.path == "false":
                break  # Every path returned before.
            self._statement(statement)
        self.frame.scopes.pop()

    def _statement(self, node: ASTNode) -> None:
        if node.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
            if len(node.children) != 1:
                raise NotModelled("a declaration without a value", node)
            declared = node.metadata["declared_symbol"].type
            kind = self._modelled(declared, node)
            self._declare(node.value.name, self._convert(node.children[0], kind), declared)
        elif node.type == ASTType.RETURN_STATEMENT:
            if self.frame.returns == NONE:
                if node.children and node.children[0].type != ASTType.NONE_LITERAL:
                    self._expression(node.children[0])
                self.frame.results.append((self.path, None))
            else:
                returns = self._modelled(self.frame.returns, node)
                value = self._convert(node.children[0], returns)
                self.frame.results.append((self.path, value))
            self.path = "false"
        elif node.type == ASTType.ASSERT_STATEMENT and "contract" not in node.metadata and len(node.children) == 1:
            self._oblige(self._boolean(node.children[0]), f"`{node.metadata['source_text']}`", node)
        elif node.type == ASTType.CONDITIONAL_STATEMENT:
            self._conditional(node.children)
        elif node.type in {ASTType.LOOP_STATEMENT, ASTType.FOR_STATEMENT}:
            self._loop(node)
        elif node.type in {ASTType.BREAK_STATEMENT, ASTType.CONTINUE_STATEMENT}:
            self._jump(node)
        elif node.type == ASTType.ASSERT_STATEMENT and "loop" in node.metadata:
            self._measure_check(node)
        else:
            self._expression(node)

    def _conditional(self, branches: list[ASTNode]) -> None:
        if not branches:
            return
        branch, *others = branches
        if branch.type == ASTType.ELSE_STATEMENT:
            self._statements(branch.children)
        elif branch.type in {ASTType.IF_STATEMENT, ASTType.ELSE_IF_STATEMENT} and isinstance(branch.value, ASTNode):
            condition = self._boolean(branch.value)
            self._branch(condition, lambda: self._statements(branch.children), lambda: self._conditional(others))
        else:
            raise NotModelled(self._name(branch), branch)

    def _branch(self, condition: str, first: Callable[[], Any], second: Callable[[], Any]) -> tuple[Any, Any]:
        """Follow both ways of a condition, and merge what they leave."""
        path, cells = self.path, self.cells
        self.path, self.cells = self.script.both(path, condition), dict(cells)
        one = first() if self.path != "false" else None
        first_path, first_cells = self.path, self.cells
        self.path, self.cells = self.script.both(path, self.script.negated(condition)), dict(cells)
        two = second() if self.path != "false" else None
        if first_path == "false" or self.path == "false":
            if self.path == "false":
                self.path, self.cells = first_path, first_cells
            return one, two
        # Where a branch cannot stop or return, its path is that of its condition, and the merged one is the old one.
        self.path = self.script.define(BOOL, f"(or {first_path} {self.path})").term
        self.cells = {
            cell: self.script.choose(condition, first_cells[cell], self.cells[cell])
            for cell in cells
            if cell in first_cells
        }
        return one, two

    # Expressions.

    def _boolean(self, node: ASTNode) -> str:
        value = self._value(node)
        if value.kind != BOOL:
            raise NotModelled(f"a condition of type {value.kind}", node)
        return value.term

    def _any(self, node: ASTNode) -> Term:
        value = self._expression(node)
        if value is None:
            raise NotModelled(self._name(node), node)
        return value

    def _value(self, node: ASTNode) -> Value:
        return self._plain(self._any(node), node)

    @staticmethod
    def _plain(value: Term, node: ASTNode) -> Value:
        """A value that the solver knows as one number or truth value."""
        if not isinstance(value, Value):
            raise NotModelled(f"a value of type {source_names(str(value.kind))} here", node)
        return value

    def _convert(self, node: ASTNode, kind: SemanticType) -> Term:
        if node.type == ASTType.NONE_LITERAL and isinstance(kind, OptionType):
            return self._built(kind, 0, ())
        return self._widened(self._any(node), kind, node)

    def _widened(self, value: Term, kind: SemanticType, node: ASTNode) -> Term:
        if value.kind == kind:
            return value
        if isinstance(kind, OptionType):
            return self._optional(value, kind, node)
        if not isinstance(value, Value) or kind not in _WIDER.get(value.kind, ()):
            raise NotModelled(f"a conversion from {value.kind} to {kind}", node)
        return self.script.widen(value, kind)

    def _number(self, number: int, node: ASTNode) -> Value:
        kind = self._kind(node)
        if kind == BOOL or not limits(kind)[0] <= number <= limits(kind)[1]:
            raise NotModelled("a number out of the range of its type", node)
        return constant(number, kind)

    def _expression(self, node: ASTNode) -> Term | None:
        """Return the value of an expression, or None when it has none that is modelled, as in a call of `print`."""
        self._steps += 1
        if self._steps > MOST_STEPS:
            raise NotModelled("so much code that the proof would be too large", self._site or node)
        if "folded_integer" in node.metadata:
            return self._number(node.metadata["folded_integer"], node)
        match node.type:
            case ASTType.INTEGER_LITERAL:
                return self._number(decode_integer_literal(str(node.value)), node)
            case ASTType.BYTE_LITERAL:
                return self._number(literal_eval(f"b'{node.value}'")[0], node)
            case ASTType.BOOLEAN_LITERAL:
                return boolean(str(node.value) == "true")
            case ASTType.IDENTIFIER:
                return self._identifier(node)
            case ASTType.UNARY_EXPRESSION:
                return self._unary(node)
            case ASTType.BINARY_EXPRESSION:
                return self._binary(node)
            case ASTType.LOGICAL_EXPRESSION:
                return self._logical(node)
            case ASTType.CHAINED_COMPARISON_EXPRESSION:
                return self._chain(node)
            case ASTType.TERNARY_EXPRESSION:
                return self._ternary(node)
            case ASTType.CAST_EXPRESSION if len(node.children) == 1:
                return self._cast(node)
            case ASTType.ASSIGNMENT_EXPRESSION:
                return self._assignment(node)
            case ASTType.CALL_EXPRESSION:
                return self._call(node)
            case ASTType.MATCH_EXPRESSION:
                return self._match(node, has_value=True)
            case ASTType.MATCH_STATEMENT:
                return self._match(node, has_value=False)
            case ASTType.RECORD_LITERAL if "." in str(node.value):
                return self._variant(node)
            case ASTType.COALESCE_EXPRESSION:
                return self._coalesce(node)
            case ASTType.TYPE_TEST:
                return self._type_test(node)
            case ASTType.CLASS_MEMBER_ACCESS if node.metadata.get("module_member_call"):
                return self._call(node.children[0])
            case ASTType.CLASS_MEMBER_ACCESS if node.metadata.get("module_member"):
                return self._global(node)
        raise NotModelled(self._name(node), node)

    def _identifier(self, node: ASTNode) -> Term:
        cell = self._find(str(node.value))
        if cell is None:
            return self._global(node)
        value = self.cells[cell]
        return value if self._kind(node) == value.kind else self._narrowed(value, node)

    def _global(self, node: ASTNode) -> Value:
        symbol = node.metadata.get("resolved_symbol")
        if isinstance(symbol, VariableSymbol) and symbol.is_const and symbol.compile_time_integer is not None:
            if self._modelled(symbol.type, node) == self._kind(node):
                return self._number(symbol.compile_time_integer, node)
        raise NotModelled(f"the variable '{source_names(str(node.value))}' of the module", node)

    def _unary(self, node: ASTNode) -> Value:
        operand = node.children[0]
        kind = self._kind(node)
        if node.value == TokenKeyword.NOT:
            return Value(BOOL, self.script.negated(self._boolean(operand)))
        if node.value == TokenOperator.MINUS and operand.type == ASTType.INTEGER_LITERAL:
            # The literal alone may not fit, as in the lowest number of a type.
            return self._number(-decode_integer_literal(str(operand.value)), node)
        if kind not in {INT8, INT32, INT64} or node.value not in {TokenOperator.MINUS, TokenOperator.TILDE}:
            raise NotModelled(f"the operator `{getattr(node.value, 'value', node.value)}` here", node)
        value = self._value(operand)
        if value.kind != kind:
            raise NotModelled(self._name(node), node)
        if node.value == TokenOperator.TILDE:
            return self.script.complement(value)
        result, check = self.script.negate(value)
        self._require([check], node)
        return result

    def _binary(self, node: ASTNode) -> Value:
        # Between two plain names or literals the parser keeps the text of all three.
        written = node.value[1] if isinstance(node.value, list) and len(node.value) == 3 else node.value
        operator = str(getattr(written, "value", written))
        if operator not in OPERATORS or len(node.children) != 2:
            raise NotModelled(f"the operator `{operator}`", node)
        kind = self._kind(node)
        left, right = (self._value(child) for child in node.children)
        if kind not in {INT8, INT32, INT64}:
            raise NotModelled(f"the operator `{operator}` with a result of type {kind}", node)
        most_shift = 32 if BYTE in {left.kind, right.kind} else None
        sides = [
            self._plain(self._widened(side, kind, child), child)
            for side, child in zip((left, right), node.children, strict=True)
        ]
        result, checks = self.script.binary(operator, *sides, most_shift=most_shift)
        self._require(checks, node)
        return result

    def _logical(self, node: ASTNode) -> Value:
        operator = str(getattr(node.value, "value", node.value)).lower()
        left_node, right_node = node.children
        if operator in {"and", "or"}:
            left = self._boolean(left_node)
            return self._lazily(left, lambda: self._boolean(right_node), stops_with=operator == "or")
        if operator in {"is", "is not"} and right_node.type == ASTType.NONE_LITERAL:
            value = self._any(left_node)
            # Any other value is there, as the one of an `Option` that an earlier test found.
            has_value = self._present(value, node)[0] if isinstance(value.kind, OptionType) else "true"
            return Value(BOOL, has_value if operator == "is not" else self.script.negated(has_value))
        left_value, right_value = self._any(left_node), self._any(right_node)
        return self._compare(operator, left_value, right_value, node)

    def _lazily(self, left: str, right: Callable[[], str], *, stops_with: bool) -> Value:
        """`and` and `or`: the right side runs only when the left one does not decide."""
        if stops_with:
            _, term = self._branch(left, lambda: None, right)
        else:
            term, _ = self._branch(left, right, lambda: None)
        decided = boolean(stops_with)
        found = Value(BOOL, term) if term is not None else decided
        return self.script.choose(left, *((decided, found) if stops_with else (found, decided)))

    def _compare(self, operator: str, left: Term, right: Term, node: ASTNode) -> Value:
        ordered = operator not in {"==", "!="}
        if not isinstance(left, Value) or not isinstance(right, Value):
            if ordered:
                raise NotModelled(f"the operator `{operator}` here", node)
            same = self._same(left, right, node)
            return Value(BOOL, same if operator == "==" else self.script.negated(same))
        if operator not in COMPARISONS or left.kind != right.kind or ordered and left.kind == BOOL:
            raise NotModelled(f"the operator `{operator}` here", node)
        return self.script.compare(operator, left, right)

    def _chain(self, node: ASTNode) -> Value:
        operators = [operator.value for operator in node.value]

        def link(index: int, left: Value) -> Value:
            right = self._value(node.children[index + 1])
            holds = self._compare(operators[index], left, right, node)
            if index + 1 == len(operators):
                return holds
            return self._lazily(holds.term, lambda: link(index + 1, right).term, stops_with=False)

        return link(0, self._value(node.children[0]))

    def _ternary(self, node: ASTNode) -> Term:
        condition = self._boolean(node.children[0])
        kind = self._kind(node)
        first, second = self._branch(
            condition,
            lambda: self._convert(node.children[1], kind),
            lambda: self._convert(node.children[2], kind),
        )
        return self._merged(condition, first, second, node)

    def _cast(self, node: ASTNode) -> Value:
        value, kind = self._value(node.children[0]), self._kind(node)
        if value.kind == BOOL != kind:
            raise NotModelled(f"a conversion from bool to {kind}", node)
        result, checks = self.script.cast(value, kind)
        self._require(checks, node)
        return result

    def _assignment(self, node: ASTNode) -> Term:
        target, source = node.children
        cell = self._find(str(target.value)) if target.type == ASTType.IDENTIFIER else None
        if cell is None or node.token is None or "compound_operand" in node.metadata:
            raise NotModelled("an assignment to something other than a local variable", node)
        operator = str(node.token.value)
        if operator in {"=", ":="}:
            value = self._convert(source, self.cells[cell].kind)
        else:
            old = self.cells[cell]
            right = self._value(source)
            if not isinstance(old, Value):
                raise NotModelled(f"the operator `{operator}` here", node)
            if operator not in {"+=", "-=", "*=", "//=", "%="} or right.kind != old.kind or old.kind == BYTE:
                raise NotModelled(f"the operator `{operator}` here", node)
            value, checks = self.script.binary(operator[:-1], old, right)
            self._require(checks, node)
        self.cells[cell] = value
        return value

    # Calls.

    def _call(self, node: ASTNode) -> Term | None:
        if "assert_comparison" in node.metadata:
            holds = self._boolean(node.metadata["assert_comparison"])
            self._oblige(holds, f"`{node.metadata['source_text']}`", node)
            return None
        symbol: Any = node.metadata.get("resolved_symbol")
        if any(child.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION} for child in node.children):
            raise NotModelled("a call with a named or a spread argument", node)
        if getattr(symbol, "is_builtin", False):
            return self._builtin(node)
        name = shown(source_names(str(node.value)))
        if not self.program.follows(symbol):
            raise NotModelled(f"the call of '{name}'", node)
        declaration = symbol.declaration
        function = declaration.value
        if function.is_async or function.type_parameters or function.effects:
            raise NotModelled(f"the call of '{name}'", node)
        arguments = []
        defaults = node.metadata["bound_argument_defaults"]
        kinds = symbol.type.parameters
        for argument, omitted, kind in zip(node.metadata["bound_arguments"], defaults, kinds, strict=True):
            if omitted:
                raise NotModelled(f"the call of '{name}' without an argument that has a default", node)
            arguments.append(self._convert(argument, self._modelled(kind, argument)))
        site = self._site
        if site is None and not self._is_own(declaration):
            self._site = node
        try:
            if any("contract" in child.metadata for child in declaration.children):
                result = self._by_contract(node, declaration, symbol, arguments)
            else:
                result = self._inline(declaration, symbol, arguments)
        except NotModelled as gap:
            if self._site is not node or gap.node is node:
                raise
            # The verified function has only the call; the code that has no translation is in another function.
            reason = gap.reason if name in gap.reason else f"{gap.reason}, in '{name}'"
            raise NotModelled(reason, node) from None
        self._site = site
        return result

    def _is_own(self, declaration: ASTNode) -> bool:
        """Whether a function was made from the verified one: its body, or a clause of its contract."""
        own = self._open[0] if self._open else None
        return (
            own is not None
            and shown(declaration.value.name) == own.value.name
            and self.program.types(declaration) is self.program.types(own)
        )

    def _builtin(self, node: ASTNode) -> Term | None:
        name = str(node.value)
        if name == "print" and len(node.children) == 1:
            self._printed(node.children[0])
            return None
        if name in {"Ok", "Err"}:
            return self._outcome(node)
        if name not in {"abs", "min", "max"}:
            raise NotModelled(f"the call of '{name}'", node)
        kind = self._kind(node)
        values = [self._value(child) for child in node.children]
        if kind == BOOL or any(value.kind != kind for value in values) or len(values) != 1 + (name != "abs"):
            raise NotModelled(f"the call of '{name}'", node)
        if name != "abs":
            first = self.script.compare("<" if name == "min" else ">", *values).term
            return self.script.choose(first, *values)
        if kind == BYTE:
            return values[0]
        negated, check = self.script.negate(values[0])
        self._oblige(check.goal, f"the absolute value fits {kind}", node, trap=check.trap)
        return self.script.choose(self.script.compare("<", values[0], constant(0, kind)).term, negated, values[0])

    def _printed(self, node: ASTNode) -> None:
        """Follow what `print` shows. Text itself cannot stop the program."""
        if node.type == ASTType.STRING_TEMPLATE:
            for part in node.children:
                self._printed(part)
        elif node.type != ASTType.STRING_LITERAL:
            self._any(node)

    def _inline(self, declaration: ASTNode, symbol: Any, arguments: list[Term]) -> Term | None:
        """Follow the body of a function in place of its call."""
        if any(declaration is item for item in self._open):
            raise NotModelled(f"'{shown(declaration.value.name)}', which calls itself", self._site or declaration)
        looped = self.loops
        frame, path = self.frame if hasattr(self, "frame") else None, self.path
        self._open.append(declaration)
        self._enter(declaration, symbol, arguments)
        self._statements(declaration.children)
        results = self.frame.results
        returns = self.frame.returns
        self._open.pop()
        if frame is not None:
            self.frame = frame
        ways = [taken for taken, _ in results]
        if returns == NONE:
            ways.append(self.path)
        # A check that fails stops the program, so whoever gets here took one of the ways out.
        self.path = path
        if looped != self.loops:
            left = reduce(self.script.either, ways, "false")
            self._assume(left)
            if left == "false":  # It only loops, so the call does not come back.
                self.path = "false"
                return None if returns == NONE else self._declared(returns)
        if returns == NONE:
            return None
        if not results or results[0][1] is None:
            raise NotModelled(f"'{shown(declaration.value.name)}', which does not return", self._site or declaration)
        *others, (_, value) = results
        for taken, other in reversed(others):
            assert value is not None and other is not None
            value = self.script.choose(taken, other, value)
        return value

    def _by_contract(self, node: ASTNode, declaration: ASTNode, symbol: Any, arguments: list[Term]) -> Term | None:
        """Use the contract of a function in place of its body: the caller keeps `requires`, and gets `ensures`."""
        name = shown(declaration.value.name)
        in_clause = any(shown(item.value.name) != item.value.name for item in self._open) or self._trusting
        if in_clause and self.program.may_not_end(declaration):
            raise NotModelled(f"'{name}' in a condition, which may not end", node)
        frame = self.frame
        site = self._site or node
        self._enter(declaration, symbol, arguments)
        self._open.append(declaration)
        body = body_name(declaration.value.name)
        returned: Term | None = None
        asked = len(self.script.lines)
        for child in declaration.children:
            if _is_contract(child, *_BEFORE):
                self._clause(child, site)
                asked = len(self.script.lines)
            elif _is_contract(child, "ensures"):
                trusting, self._trusting = self._trusting, True
                self._assume(self._boolean(child.children[0]))
                self._trusting = trusting
            elif child.type == ASTType.VARIABLE_DECLARATION or child.type == ASTType.RETURN_STATEMENT:
                source = child.children[0]
                if source.type == ASTType.CALL_EXPRESSION and source.value == body:
                    returned = self._result(symbol, declaration, arguments)
                else:
                    returned = self._any(source)
                if child.type == ASTType.VARIABLE_DECLARATION and returned is not None:
                    self._declare(child.value.name, returned)
            elif not (child.type == ASTType.CALL_EXPRESSION and child.value == body):
                raise NotModelled(f"the call of '{name}'", node)
        self._open.pop()
        self.frame = frame
        self._check_consistency(f"the contract of '{name}'", site, asked)
        return returned

    def _result(self, symbol: Any, declaration: ASTNode, arguments: list[Term]) -> Term | None:
        """A value of which only the contract is known. A pure function gives the same one for the same arguments."""
        returns = symbol.type.returns
        if (returns.wide or returns) == NONE:
            return None
        key = (id(declaration), tuple(arguments))
        result = self._results.get(key) if declaration.value.is_pure else None
        if result is None:
            self._modelled(returns, declaration)
            result = self._declared(returns)
            self._results[key] = result
            name = shown(source_names(declaration.value.name))
            self.calls.append(CallShown(name, tuple(arguments), result, self.path))
        else:
            self._assume_refinement(returns, result)
        return result


def conditions(program: Program, module: str, subject: Subject, refused: frozenset[Key] = frozenset()) -> Conditions:
    """Return what has to hold in a function; raise `NotModelled` when a part of it has no exact translation."""
    follower = _Follower(program, refused)
    try:
        follower.follow(module, subject)
    except RecursionError:
        raise NotModelled("an expression that nests too deeply", subject.node) from None
    return Conditions(
        follower.script,
        follower.obligations,
        follower.parameters,
        follower.calls,
        follower.partial,
        follower.traps,
    )


__all__ = ["NO_KEY", "Conditions", "Key", "Obligation", "conditions"]
