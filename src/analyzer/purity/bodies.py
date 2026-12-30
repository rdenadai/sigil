"""Walk an analyzed body and record what it does, for `pure` functions and for calls that must have no effects."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from typing import Any

from src.analyzer.iterables import CONTAINER, NEEDLE
from src.analyzer.expressions.ordering import ORDER_OPERATORS
from src.analyzer.purity.bindings import BindingScannerMixin
from src.analyzer.purity.calls import CallScannerMixin
from src.analyzer.purity.cells import (
    CAPTURED,
    ELEMENT,
    MODULE,
    OUTSIDE,
    PARAMETER,
    REACHABLE,
    Cell,
    Root,
    join,
)
from src.analyzer.purity.facts import (
    BOUND_CALL,
    FINISHES_IT,
    MODULE_READ,
    PARAMETER_WRITE,
    PROMISE,
    UNKNOWN,
    Cause,
    Fact,
    Facts,
)
from src.analyzer.purity.frames import Frame, FrameMixin, Specialized, ValueCall
from src.analyzer.purity.members import MemberScannerMixin
from src.analyzer.purity.statements import StatementScannerMixin
from src.analyzer.purity.static_values import StaticValueScannerMixin
from src.analyzer.purity.texts import COMPARE, EQUALS, TextScannerMixin
from src.analyzer.symbols import FunctionSymbol, VariableSymbol
from src.analyzer.types import (
    NONE,
    STRING,
    ArrayType,
    CollectionType,
    IteratorType,
    JunctionType,
    MapType,
    MatrixType,
    SemanticType,
    TupleType,
)
from src.lexer.token import TokenKeyword, TokenOperator
from src.parser.schema import ASTNode, ASTType

_COMPARISONS = {"==", "!="} | ORDER_OPERATORS
# The value of these nodes is a value of their children.
TRANSPARENT = frozenset(
    {
        ASTType.TERNARY_EXPRESSION,
        ASTType.AWAIT_EXPRESSION,
        ASTType.COALESCE_EXPRESSION,
        ASTType.NAMED_ARGUMENT,
    }
)
# An operator, a literal of a collection, or another node whose value is new, except for the values that it holds.
HOLDERS = frozenset(
    {
        ASTType.BINARY_EXPRESSION,
        ASTType.TYPE_TEST,
        ASTType.RANGE_EXPRESSION,
        ASTType.JUNCTION_LITERAL,
        ASTType.ARRAY_LITERAL,
        ASTType.LIST_LITERAL,
        ASTType.MATRIX_LITERAL,
    }
)
# Nothing runs, and the value is new.
PLAIN = frozenset(
    {
        ASTType.BOOLEAN_LITERAL,
        ASTType.BYTE_LITERAL,
        ASTType.CHAR_LITERAL,
        ASTType.NUMBER_LITERAL,
        ASTType.INTEGER_LITERAL,
        ASTType.FLOAT_LITERAL,
        ASTType.COMPLEX_LITERAL,
        ASTType.STRING_LITERAL,
        ASTType.ELLIPSIS_LITERAL,
        ASTType.NONE_LITERAL,
        ASTType.OBJECT_LITERAL,
        ASTType.CALLABLE_LITERAL,
        ASTType.COMPTIME_EXPRESSION,
        ASTType.NUMERIC_VALUE_PLACEHOLDER,
        ASTType.BREAK_STATEMENT,
        ASTType.CONTINUE_STATEMENT,
        ASTType.NEWLINE,
    }
)
# Declarations inside a module that their own units describe.
SEPARATE = frozenset(
    {
        ASTType.CLASS_DECLARATION,
        ASTType.ENUM_DECLARATION,
        ASTType.RECORD_DECLARATION,
        ASTType.REFINEMENT_DECLARATION,
        ASTType.TYPE_ALIAS_DECLARATION,
        ASTType.PROTOCOL_DECLARATION,
        ASTType.EFFECT_DECLARATION,
        ASTType.LITERAL_DECLARATION,
        ASTType.IMPORT_STATEMENT,
        ASTType.MODULE_DECLARATION,
        ASTType.EXPORT_DECLARATION,
        ASTType.TEST_DECLARATION,
        ASTType.EXTERN_DECLARATION,
        ASTType.MAIN_DECLARATION,
    }
)
# Read by the node that contains them, and never alone.
PARTS = frozenset(
    {
        ASTType.IF_STATEMENT,
        ASTType.ELSE_IF_STATEMENT,
        ASTType.ELSE_STATEMENT,
        ASTType.CATCH_CLAUSE,
        ASTType.FINALLY_CLAUSE,
        ASTType.HANDLER_CLAUSE,
        ASTType.MATCH_ARM,
        ASTType.OR_PATTERN,
        ASTType.RANGE_PATTERN,
        ASTType.BINDING_PATTERN,
        ASTType.TUPLE_PATTERN,
        ASTType.LIST_PATTERN,
        ASTType.REST_PATTERN,
        ASTType.STRUCT_PATTERN,
        ASTType.WILDCARD_PATTERN,
        ASTType.IDENTIFIER_PATTERN,
        ASTType.RESULT_PATTERN,
        ASTType.TYPE_PATTERN,
        ASTType.CLASS_ATTRIBUTE,
        ASTType.CLASS_METHOD,
        ASTType.RECORD_FIELD,
        ASTType.PROTOCOL_METHOD,
        ASTType.PROTOCOL_ASSOCIATED_TYPE,
        ASTType.PROTOCOL_FIELD,
        ASTType.EFFECT_OPERATION,
        ASTType.CONTRACT_CLAUSE,
        ASTType.GENERIC_TYPE,
        ASTType.JUNCTION_TYPE,
        ASTType.BOUND_LIST,
        ASTType.ROW_TYPE,
        ASTType.ROW_FIELD,
    }
)


def _operator(node: ASTNode) -> str:
    value = node.value[1] if isinstance(node.value, list) else node.value
    return str(value.value if isinstance(value, (TokenKeyword, TokenOperator)) else value).lower()


def method_name(node: ASTNode) -> str:
    return ASTType(node.type).name.lower()


class BodyScanner(
    CallScannerMixin,
    MemberScannerMixin,
    TextScannerMixin,
    BindingScannerMixin,
    StatementScannerMixin,
    StaticValueScannerMixin,
    FrameMixin,
):
    def __init__(self, program: Any, home: Any) -> None:
        self.program = program
        self.home = home
        self.frame = Frame()
        # The function being read and, before it, the ones around it.
        self.stack = [self.frame]
        # The functions that are read, in the order in which they end.
        self.frames: list[Frame] = []
        self.functions: dict[int, Frame] = {}
        # The function of the module that is read.
        self.unit: Frame | None = None
        self.scopes: list[tuple[Frame, dict[str, Cell | None]]] = []
        self.values: dict[int, Cell | None] = {}
        self.has_closures = False
        # Whether a callee only runs once someone reads from the iterator that has it.
        self.late = False
        # The cells of objects that exist outside of the body.
        self.rooted: list[Cell] = []
        self.value_calls: list[ValueCall] = []
        # What the handlers around the current point take, and the result of the handler whose clause is read.
        self.handled: list[dict[str, set[str]]] = []
        self.handles: list[Cell] = []
        # The errors that a `?` can give to the `catch` clauses around the current point.
        self.caught: list[Cell] = []
        # A new object at the start of each part of the body that can run again, or in another order. An object that
        # was made in the same step is only what the statements since then made of it, so a write to it changes nothing
        # that a later statement puts in the same cell.
        self.step = object()
        self.steps: list[tuple[object, bool]] = []
        # Whether the current point is in a loop, or in a computation with a handler.
        self.repeats = False
        # The custom literal being expanded; its conversion is code of another place.
        self.literal: ASTNode | None = None
        # The value of each local name that is called, by the id() of the call.
        self.called: dict[int, Cell] = {}
        # The values that must be pure functions, by the id() of the expression.
        self.checked: dict[int, tuple[ASTNode, Cell | None]] = {}

    # Entry points, one for each kind of unit.

    def scan_function(self, function: Any, children: Iterable[ASTNode], kind: Any) -> Facts:
        frame = self.function_frame(function, children, kind)
        if (finishing := self.program.finishing(function)) is not None:
            # Ending a value is a change of it, whatever the body does: its owner cannot use it any more.
            node, name = finishing
            frame.facts.record((PARAMETER_WRITE, name, ()), Cause(node, self.home, FINISHES_IT))
        return self.finished(frame)

    def finished(self, frame: Frame) -> Facts:
        self.finish()
        return replace(self.summary(frame), aliases=self.module_aliases())

    def scan_statements(
        self, statements: Iterable[ASTNode], parameters: Iterable[str] = (), given: Any = None
    ) -> Facts:
        """Scan module statements, or the initializers of a class or a record and the defaults of a parameter."""
        frame = self.frame
        self.scopes.append((frame, {name: self.parameter(frame, name) for name in parameters}))
        # The initializers of a class fill its object, without a statement that says so.
        frame.reaches_out = True
        for statement in statements:
            if statement.type == ASTType.CLASS_ATTRIBUTE:
                value = self.expression(statement.children[0]) if statement.children else None
                if value is not None:
                    join(self.scopes[0][1]["self"].field(statement.value.name), value)  # type: ignore[union-attr]
            elif statement.type not in SEPARATE:
                # A default is one expression, and its value is what the parameter gets.
                self.give(self.statement(statement))
        if given is not None:
            function, bindings = given
            self.apply_open(self.program.facts(function), function, bindings)
        self.frames.append(frame)
        return self.finished(frame)

    def scan_operation(self, name: str, kind: SemanticType, node: ASTNode) -> Facts:
        """Scan the text, the comparison or the hash of a value that a caller gives."""
        value = self.parameter(self.frame, "self", kind)
        if name == EQUALS:
            self.compare(value, value, kind, node)
        elif name == COMPARE:
            self.order(value, value, kind, node)
        else:
            self.operate(name, (value,), kind, node)
        self.frames.append(self.frame)
        return self.finished(self.frame)

    def scan_value(self, node: ASTNode) -> Cell | None:
        self.scopes.append((self.frame, {}))
        value = self.expression(node)
        self.frames.append(self.frame)
        self.finish()
        return value

    def can_change(self, kind: SemanticType | None) -> bool:
        """Whether a value of a type, or a value inside it, can change."""
        return self.program.can_change(kind, self.home)

    def outside(self, root: Root) -> Cell:
        cell = Cell(root, opaque=True)
        self.rooted.append(cell)
        if root.kind == PARAMETER:
            root.owner[0].rooted.append(cell)
        return cell

    def parameter(self, frame: Frame, name: str, kind: SemanticType | None = None) -> Cell | None:
        cell = None
        if self.can_change(kind):
            cell = Cell(Root(PARAMETER, (frame, name)))
            self.rooted.append(cell)
            frame.rooted.append(cell)
        frame.parameters[name] = cell
        return cell

    def function_frame(
        self, function: Any, children: Iterable[ASTNode], kind: Any, node: ASTNode | None = None
    ) -> Frame:
        frame = Frame(function, kind, self.home, node)
        self.functions[id(function)] = frame
        if not self.scopes and self.program.has_unit(function):
            self.unit = frame
        names = [parameter.name for parameter in function.params]
        kinds: dict[str, SemanticType] = {}
        if frame.kind is not None:
            known = frame.kind.parameter_names
            kinds = dict(zip(names if len(names) == len(frame.kind.parameters) else known, frame.kind.parameters))
        scope = {name: self.parameter(frame, name, kinds.get(name)) for name in names}
        if "self" not in scope and not self.scopes:
            # A method can leave `self` out of its parameters.
            scope["self"] = self.parameter(frame, "self")
        if not self.scopes and function.name == "new":
            self.fill_fields(function, scope["self"])
        if self.scopes:
            # A module function has a unit for each default.
            for index, parameter in enumerate(function.params):
                if parameter.default is not None:
                    frame.defaults[parameter.name] = self.default_frame(parameter, names[:index], kinds)
        self.enter(frame, scope)
        for statement in children:
            value = self.statement(statement)
            if function.name == "<lambda>":
                self.give(value)
        self.leave(frame)
        return frame

    def default_frame(self, parameter: Any, names: list[str], kinds: dict[str, SemanticType]) -> Frame:
        """The default of a parameter of a local function runs in each call that omits it."""
        frame = Frame(parameter, None, self.home)
        self.functions[id(parameter)] = frame
        self.enter(frame, {name: self.parameter(frame, name, kinds.get(name)) for name in names})
        self.give(self.expression(parameter.default))
        self.leave(frame)
        return frame

    def enter(self, frame: Frame, scope: dict[str, Cell | None]) -> None:
        self.stack.append(frame)
        self.frame = frame
        self.steps.append((self.step, self.repeats))
        # The code around a local function can give what it captured another value before a call.
        self.step, self.repeats = object(), len(self.stack) > 2
        self.scopes.append((frame, scope))
        frame.scope = scope
        frame.around = self.handled, self.handles, self.caught
        self.handled, self.handles, self.caught = [], [], []

    def leave(self, frame: Frame) -> None:
        self.handled, self.handles, self.caught = frame.around
        self.scopes.pop()
        self.stack.pop()
        self.step, self.repeats = self.steps.pop()
        self.frame = self.stack[-1]
        frame.done = True
        if frame.again is not None:
            for value in frame.results:
                join(frame.again, value)
        self.frames.append(frame)

    def new(self, *, opaque: bool = False) -> Cell:
        """The cell of an object that the current statement makes."""
        cell = Cell(opaque=opaque)
        cell.fresh = self.step
        return cell

    def closure(self, frame: Frame) -> Cell:
        """The value of a local function or a lambda. Whoever has it can reach what it captured."""
        self.has_closures = True
        captured = [*frame.captured, *(cell for default in frame.defaults.values() for cell in default.captured)]
        if not captured:
            return Cell.of_function(frame)
        cell = Cell(functions=(frame,))
        for position, part in enumerate({id(part.find()): part for part in captured}.values()):
            join(cell.field(f"{CAPTURED}{position}"), part)
        return cell

    # Facts.

    def add(
        self, fact: Fact, node: ASTNode, text: str, callee: Any = None, of: Fact = (), help: str | None = None
    ) -> None:
        self.frame.facts.record(fact, Cause(self.literal or node, self.home, text, callee, of, help))

    # Names.

    def lookup(self, name: str) -> tuple[bool, Cell | None]:
        for frame, scope in reversed(self.scopes):
            if name in scope:
                cell = scope[name]
                if frame is not self.frame and cell is not None:
                    for inner in reversed(self.stack):
                        if inner is frame:
                            break
                        inner.captured.append(cell)
                return True, cell
        return False, None

    def module_variable(self, symbol: VariableSymbol, node: ASTNode, *, write: bool = False) -> Cell | None:
        owner = self.program.variable(symbol)
        if not write:
            self.add((MODULE_READ, owner), node, f"reads the {self.program.variable_name(owner)}")
        if not self.can_change(symbol.type):
            return None
        cell = self.outside(Root(MODULE, owner, (REACHABLE,)))
        if functions := self.program.initial_functions(symbol):
            cell.functions, cell.opaque = {id(function): function for function in functions}, False
        return cell

    def named(self, symbol: Any, node: ASTNode) -> Cell | None:
        if isinstance(symbol, VariableSymbol) and self.program.is_module_variable(symbol, self.home):
            return self.module_variable(symbol, node)
        if isinstance(symbol, FunctionSymbol):
            return Cell.of_function(self.function_value(symbol, node))
        if isinstance(symbol, VariableSymbol) and symbol.callable_target is not None and not symbol.reassigned:
            return Cell.of_function(self.function_target(symbol.callable_target))
        if symbol is not None and not isinstance(symbol, VariableSymbol):
            return None  # A type or a module is no value.
        # A name of the code around the call in question.
        return self.unknown()

    def unknown(self) -> Cell:
        """A value that something else can still hold, so changing it is not a change of a new object."""
        return self.outside(Root(OUTSIDE, "", (REACHABLE,)))

    def function_target(self, symbol: FunctionSymbol) -> Any:
        declaration = symbol.declaration
        frame = self.functions.get(id(declaration.value)) if isinstance(declaration, ASTNode) else None
        # A call of the function by itself is a call of a function of the module, with objects of its own.
        return frame if frame is not None and frame is not self.unit else symbol

    def function_value(self, symbol: FunctionSymbol, node: ASTNode) -> Any:
        target = self.function_target(symbol)
        types = node.metadata.get("resolved_type_arguments", ())
        if not symbol.type_parameters or len(types) != len(symbol.type_parameters):
            return target
        local = isinstance(target, Frame)
        unit = target.function if local else self.program.unit(symbol)
        facts = target.facts if local else self.program.facts(unit) if unit is not None else Facts()
        given = Frame()
        outer, self.frame = self.frame, given
        self.apply_open(facts, unit, dict(zip(symbol.type_parameters, types, strict=True)), node)
        if local and target.local_calls:
            self.add((UNKNOWN,), node, f"{self.calls(symbol.name)}, which calls other local functions")
        self.frame = outer
        return Specialized(target, types, given.facts)

    def apply_open(
        self, facts: Facts, unit: Any, bindings: dict[str, SemanticType], node: ASTNode | None = None
    ) -> None:
        """Add what the methods of the type arguments of a function do, at a node or where the function calls them."""
        for fact, cause in facts.found.items():
            if fact[0] in {BOUND_CALL, PROMISE}:
                kind = PROMISE if node is not None and getattr(unit, "is_pure", False) else BOUND_CALL
                for argument in self.type_arguments(fact[1], bindings):
                    self.bound_call((kind, *fact[1:]), argument, node or cause.node, cause.text, unit)

    def type_of(self, node: ASTNode) -> SemanticType | None:
        return self.home.node_types.get(id(node))

    # Statements.

    def block(self, statements: Iterable[ASTNode], names: dict[str, Cell | None] | None = None) -> Cell | None:
        self.scopes.append((self.frame, dict(names or {})))
        value = None
        for statement in statements:
            value = self.statement(statement)
        self.scopes.pop()
        return value

    def statement(self, node: ASTNode) -> Cell | None:
        if node.type == ASTType.ASSIGNMENT_EXPRESSION:
            return self._assignment_expression(node, statement=True)
        if node.type == ASTType.DESTRUCTURING_ASSIGNMENT:
            self._destructuring_assignment(node, statement=True)
            return None
        visit: Callable[[ASTNode], Cell | None] | None = getattr(self, f"_{method_name(node)}", None)
        return visit(node) if visit is not None else self.expression(node)

    def _function_declaration(self, node: ASTNode) -> None:
        if not self.scopes or self.frame.function is None:
            return None  # A function of the module has its own unit.
        frame = self.function_frame(node.value, node.children, self.type_of(node), node)
        self.scopes[-1][1][node.value.name] = self.closure(frame)
        return None

    def _decorator(self, node: ASTNode) -> None:
        decorator = self.expression(node.value)
        target = node.children[-1]
        name = target
        while name.type == ASTType.DECORATOR:
            name = name.children[-1]
        if self.frame.function is None or name.type != ASTType.FUNCTION_DECLARATION:
            if target.type == ASTType.DECORATOR:
                self.statement(target)
            return
        self.statement(target)
        known, function = self.lookup(name.value.name)
        # The name means what the decorator returns, and the decorator runs here.
        given = {"0": function} if known else {}
        result = self.call_value(decorator, self.type_of(node.value), given, node.value, self.shown(node.value))
        self.scopes[-1][1][name.value.name] = result if result is not None else self.unknown()

    # Expressions.

    def expression(self, node: ASTNode) -> Cell | None:
        if id(node) in self.values:
            return self.values[id(node)]
        value = self.evaluate(node)
        if id(node) in self.program.checks:
            self.checked[id(node)] = node, value
        return value

    def evaluate(self, node: ASTNode) -> Cell | None:
        kind = self.type_of(node)
        value = self.visit_expression(node)
        if kind is None:
            return value
        if not self.can_change(kind):
            return None
        if (
            value is None
            and node.type == ASTType.CAST_EXPRESSION
            and not any(self.can_change(self.type_of(part)) for part in node.children)
        ):
            return self.new()  # A number as one of the types of a union, which only this code has.
        # A rule that gives no value for a type that can change did not follow it.
        return value if value is not None else self.unknown()

    def visit_expression(self, node: ASTNode) -> Cell | None:
        kind = node.type
        if kind == ASTType.IDENTIFIER:
            return self.identifier(node)
        if kind == ASTType.LAMBDA_EXPRESSION:
            if self.frame.function is None and len(self.scopes) == 1:
                self.program.register_lambda(node, self.home)
            return self.closure(self.function_frame(node.value, node.children, self.type_of(node), node))
        visit = getattr(self, f"_{method_name(node)}", None)
        if visit is not None:
            return visit(node)
        if kind == ASTType.COMPTIME_EXPRESSION and self.program.checks:
            # A check may leave the operand unfolded. Prove its callback
            # obligations without attributing compile-time calls to the enclosing body.
            operand = BodyScanner(self.program, self.home)
            operand.scan_value(node.children[0])
            self.checked.update(operand.checked)
            return self.new()
        if kind in PLAIN:
            return self.new()
        if kind in HOLDERS or kind in TRANSPARENT:
            return self.held(node)
        self.add((UNKNOWN,), node, f"has a {method_name(node).replace('_', ' ')} that cannot be checked")
        self.held(node)
        return self.unknown()

    def identifier(self, node: ASTNode) -> Cell | None:
        name = str(node.value)
        for _, scope in reversed(self.scopes):
            if name in scope:
                # A closure that captures a number captures nothing that can change.
                return self.lookup(name)[1] if self.can_change(self.type_of(node)) else None
        return self.named(node.metadata.get("resolved_symbol") or self.home.current_scope.lookup(name), node)

    def held(self, node: ASTNode, values: list[Cell | None] | None = None) -> Cell | None:
        """The values of the parts of a node: the node is one of them, or is new and holds them."""
        parts = [node.value] if isinstance(node.value, ASTNode) else []
        if isinstance(node.value, (list, tuple)):
            parts = [part for part in node.value if isinstance(part, ASTNode)]
        if values is None:
            values = [self.expression(part) for part in (*parts, *node.children)]
        result: Cell | None = None
        if node.type in TRANSPARENT:
            for value in values[-2:] if node.type == ASTType.TERNARY_EXPRESSION else values:
                result = join(result, value)
            return result
        result = self.new()
        children = (*parts, *node.children)
        spreads = [child.type == ASTType.SPREAD_EXPRESSION for child in children]
        by_position = node.type == ASTType.TUPLE_LITERAL and not any(spreads)
        if node.type == ASTType.BINARY_EXPRESSION and isinstance(self.type_of(node), MatrixType):
            return result  # The elements are copied, so a change of the result does not reach an operand.
        for position, (value, spread) in enumerate(zip(values, spreads, strict=True)):
            if value is not None:
                name = str(position) if by_position else ELEMENT
                join(result.field(name), value.field(ELEMENT) if spread else value)
        return result

    def _logical_expression(self, node: ASTNode) -> Cell | None:
        operator = _operator(node)
        left, right = node.children
        if operator in {"in", "not in"}:
            result = self.held(node)
            self.search(left, right, node)
            return result
        values = [self.expression(child) for child in node.children]
        self.compare_operands(operator, node.children, values, node)
        return self.held(node, values)

    def _chained_comparison_expression(self, node: ASTNode) -> Cell | None:
        values = [self.expression(child) for child in node.children]
        for index, operator in enumerate(node.value):
            pair = slice(index, index + 2)
            self.compare_operands(operator.value, node.children[pair], values[pair], node)
        return self.held(node, values)

    def compare_operands(
        self, operator: str, operands: list[ASTNode], values: Sequence[Cell | None], node: ASTNode
    ) -> None:
        """Add what a comparison does. An operand can have a wider type than the other, whose parts are others."""
        if operator not in _COMPARISONS:
            return
        run: Callable[..., None] = self.order if operator in ORDER_OPERATORS else self.compare
        kinds = [self.type_of(operand) for operand in operands]
        if NONE in kinds:
            return  # Only the presence of a value is read.
        if kinds[0] == kinds[1]:
            run(*values, kinds[0], node)
            return
        for kind in kinds:
            if any(True for _ in self.text_objects(kind)):
                first, second = (value.collapse() if value is not None else None for value in values)
                run(first, second, kind, node)

    def search(self, value: ASTNode, container: ASTNode, node: ASTNode) -> None:
        """Add what `value in container` does."""
        kind, held, wanted = self.type_of(container), self.expression(container), self.expression(value)
        if (calls := node.metadata.get("container_call")) is not None:
            held, wanted = (
                part.field(ELEMENT) if part is not None and isinstance(self.type_of(child), JunctionType) else part
                for part, child in ((held, container), (wanted, value))
            )
            self.scopes.append((self.frame, {CONTAINER: held, NEEDLE: wanted}))
            pending = [calls]
            while pending:  # A pair of members of a junction has a call of its own.
                call = pending.pop()
                if isinstance(call, tuple):
                    pending.extend(call)
                elif call is not None:
                    self.expression(call)
            self.scopes.pop()
            return
        if not any(True for _ in self.text_objects(kind)):
            return
        members = kind.members if isinstance(kind, JunctionType) else (kind,)
        for member in members:
            element = held.field(ELEMENT) if held is not None else None
            if isinstance(kind, JunctionType) and element is not None:
                element = element.collapse()
            if isinstance(member, MapType):
                self.look_up(element, wanted, member.key, node)
            elif isinstance(member, CollectionType) and member.name.startswith("set["):
                self.look_up(element, wanted, member.element, node)
            elif isinstance(member, (ArrayType, CollectionType)):
                self.compare(element, wanted, member.element, node)
            elif isinstance(member, TupleType):
                for part in member.elements:
                    self.compare(held.collapse() if held is not None else None, wanted, part, node)

    def _set_literal(self, node: ASTNode) -> Cell | None:
        result = self.held(node)
        kind = self.type_of(node)
        if result is not None and isinstance(kind, (CollectionType, MapType)):
            keys = result.field(ELEMENT)
            self.look_up(keys, keys, kind.key if isinstance(kind, MapType) else kind.element, node)
        return result

    _map_literal = _set_literal

    def _tuple_literal(self, node: ASTNode) -> Cell | None:
        """A tuple holds frozen copies of its parts."""
        result = self.held(node)
        self.copy_keys(result, self.type_of(node), node)
        return result

    def _cast_expression(self, node: ASTNode) -> Cell | None:
        value: Cell | None = None
        for child in node.children:
            value = join(value, self.expression(child))
            if self.type_of(node) == STRING:
                self.text(value, self.type_of(child), node)
            else:
                self.copy_keys(value, self.type_of(node), node)
        return value

    def element(self, value: Cell | None, kind: SemanticType | None) -> Cell | None:
        """What an iterator over a value gives. For a map it is a new entry, which holds a key and a value."""
        if value is None:
            return None
        if not isinstance(kind, MapType):
            return value.field(ELEMENT)
        entry = Cell()
        join(entry.field(ELEMENT), value.field(ELEMENT))
        return entry

    def _index_expression(self, node: ASTNode) -> Cell | None:
        """A member of a junction, or the same place of each of its members."""
        value, *_ = [self.expression(child) for child in node.children]
        return value.collapse() if value is not None else None

    def _spread_expression(self, node: ASTNode) -> Cell | None:
        return self.expression(node.children[0]) if node.children else None

    def _map_entry(self, node: ASTNode) -> Cell | None:
        value = None
        for child in node.children:
            value = join(value, self.expression(child))
        return value

    def _pipe_expression(self, node: ASTNode) -> Cell | None:
        left, right = node.children
        value = self.expression(left)
        # The analyzed stage names the piped value again.
        self.values[id(left)] = value
        if "pipe_member_call" in node.metadata:
            return self.expression(node.metadata["pipe_member_call"])
        if "resolved_symbol" in node.metadata or "junction_callable_receiver_expression" in node.metadata:
            arguments = [left, *(right.children if right.type == ASTType.CALL_EXPRESSION else ())]
            return self.call(node, str(right.value), arguments)
        self.scopes.append((self.frame, {"_": value}))
        result = self.expression(right)
        self.scopes.pop()
        return result

    def _custom_numeric_literal(self, node: ASTNode) -> Cell | None:
        expanded = node.metadata.get("expanded_expression")
        if not isinstance(expanded, ASTNode):
            return None
        # The conversion reads the names of the module that declares the literal, not the ones around the literal.
        outer, self.scopes = self.scopes, [(self.frame, {})]
        around, self.literal = self.literal, self.literal or node
        value = self.expression(expanded)
        self.scopes, self.literal = outer, around
        return value

    def _record_literal(self, node: ASTNode) -> Cell | None:
        result = self.new()
        for child in node.children:
            value = self.expression(child.children[0] if child.children else child)
            if child.type == ASTType.SPREAD_EXPRESSION:
                join(result, value)
            elif value is not None:
                join(result.field(str(child.value)), value)
        self.record_defaults(node, result)
        return result

    def consume(self, value: Cell | None, source: ASTNode, node: ASTNode) -> None:
        if isinstance(self.type_of(source), IteratorType):
            help = "Take a list and make the iterator in the function"
            self.write(value, node, "reads from an iterator, which moves it", help=help, stores=False)


__all__ = ["HOLDERS", "PARTS", "PLAIN", "SEPARATE", "TRANSPARENT", "BodyScanner", "Frame"]
