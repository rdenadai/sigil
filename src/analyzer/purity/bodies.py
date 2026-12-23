"""Walk an analyzed body and record what it does, for `pure` functions and for calls that must have no effects."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from typing import Any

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
    BLOCKING,
    BOUND_CALL,
    CAPTURE_WRITE,
    EFFECT,
    GLOBAL_WRITE,
    MODULE_READ,
    PROMISE,
    UNKNOWN,
    Cause,
    Fact,
    Facts,
)
from src.analyzer.purity.frames import Frame, FrameMixin, Specialized, ValueCall
from src.analyzer.purity.members import MemberScannerMixin
from src.analyzer.symbols import FunctionSymbol, VariableSymbol
from src.analyzer.types import IteratorType, MapType, SemanticType
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType

# The value of these nodes is a value of their children.
TRANSPARENT = frozenset(
    {
        ASTType.TERNARY_EXPRESSION,
        ASTType.AWAIT_EXPRESSION,
        ASTType.COALESCE_EXPRESSION,
        ASTType.CAST_EXPRESSION,
        ASTType.NAMED_ARGUMENT,
    }
)
# An operator, a literal of a collection, or another node whose value is new, except for the values that it holds.
HOLDERS = frozenset(
    {
        ASTType.BINARY_EXPRESSION,
        ASTType.LOGICAL_EXPRESSION,
        ASTType.CHAINED_COMPARISON_EXPRESSION,
        ASTType.TYPE_TEST,
        ASTType.RANGE_EXPRESSION,
        ASTType.ASSERT_STATEMENT,
        ASTType.JUNCTION_LITERAL,
        ASTType.ARRAY_LITERAL,
        ASTType.LIST_LITERAL,
        ASTType.TUPLE_LITERAL,
        ASTType.SET_LITERAL,
        ASTType.MAP_LITERAL,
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
        ASTType.RECORD_DECLARATION,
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
        ASTType.GENERIC_TYPE,
        ASTType.JUNCTION_TYPE,
        ASTType.ROW_TYPE,
        ASTType.ROW_FIELD,
    }
)


def method_name(node: ASTNode) -> str:
    return ASTType(node.type).name.lower()


class BodyScanner(CallScannerMixin, MemberScannerMixin, FrameMixin):
    def __init__(self, program: Any, home: Any) -> None:
        self.program = program
        self.home = home
        self.frame = Frame()
        # The function being read and, before it, the ones around it.
        self.stack = [self.frame]
        # The functions that are read, in the order in which they end.
        self.frames: list[Frame] = []
        self.functions: dict[int, Frame] = {}
        self.scopes: list[tuple[Frame, dict[str, Cell | None]]] = []
        self.values: dict[int, Cell | None] = {}
        self.has_closures = False
        # The cells of objects that exist outside of the body.
        self.rooted: list[Cell] = []
        self.value_calls: list[ValueCall] = []
        # What the handlers around the current point take, and the result of the handler whose clause is read.
        self.handled: list[dict[str, set[str]]] = []
        self.handles: list[Cell] = []
        # The errors that a `?` can give to the `catch` clauses around the current point.
        self.caught: list[Cell] = []
        # The custom literal being expanded; its conversion is code of another place.
        self.literal: ASTNode | None = None
        # The value of each local name that is called, by the id() of the call.
        self.called: dict[int, Cell] = {}
        # The values that must be pure functions, by the id() of the expression.
        self.checked: dict[int, tuple[ASTNode, Cell | None]] = {}

    # Entry points, one for each kind of unit.

    def scan_function(self, function: Any, children: Iterable[ASTNode], kind: Any) -> Facts:
        frame = self.function_frame(function, children, kind)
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
        for statement in statements:
            if statement.type == ASTType.CLASS_ATTRIBUTE:
                value = self.expression(statement.children[0]) if statement.children else None
                if value is not None:
                    join(self.scopes[0][1]["self"].field(statement.value.name), value)  # type: ignore[union-attr]
            elif statement.type not in SEPARATE:
                # A default is one expression, and its value is what the parameter gets.
                join(frame.result, self.statement(statement))
        if given is not None:
            function, bindings = given
            self.apply_open(self.program.facts(function), function, bindings)
        self.frames.append(frame)
        return self.finished(frame)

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
                join(frame.result, value)
        self.leave(frame)
        return frame

    def default_frame(self, parameter: Any, names: list[str], kinds: dict[str, SemanticType]) -> Frame:
        """The default of a parameter of a local function runs in each call that omits it."""
        frame = Frame(parameter, None, self.home)
        self.functions[id(parameter)] = frame
        self.enter(frame, {name: self.parameter(frame, name, kinds.get(name)) for name in names})
        join(frame.result, self.expression(parameter.default))
        self.leave(frame)
        return frame

    def enter(self, frame: Frame, scope: dict[str, Cell | None]) -> None:
        self.stack.append(frame)
        self.frame = frame
        self.scopes.append((frame, scope))
        frame.around = self.handled, self.handles, self.caught
        self.handled, self.handles, self.caught = [], [], []

    def leave(self, frame: Frame) -> None:
        self.handled, self.handles, self.caught = frame.around
        self.scopes.pop()
        self.stack.pop()
        self.frame = self.stack[-1]
        frame.done = True
        self.frames.append(frame)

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
        return frame or symbol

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
                self.bound_call((kind, *fact[1:]), bindings.get(fact[1]), node or cause.node, cause.text, unit)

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

    def _variable_declaration(self, node: ASTNode) -> None:
        value = self.expression(node.children[0]) if node.children else None
        if value is None and self.can_change(self.type_of(node)):
            value = Cell()
        value = value.stored() if value is not None else None
        if self.is_local:
            self.scopes[-1][1][node.value.name] = value
        else:
            self.initialize(node.metadata.get("declared_symbol"), value, node)

    @property
    def is_local(self) -> bool:
        return self.frame.function is not None or len(self.scopes) > 1

    def initialize(self, symbol: Any, value: Cell | None, node: ASTNode) -> None:
        """Give a module variable its first value, which other variables can hold too."""
        if isinstance(symbol, VariableSymbol) and value is not None:
            variable = self.module_variable(symbol, node, write=True)
            if variable is not None:
                variable.opaque = False
            join(variable, value)

    _constant_declaration = _variable_declaration

    def _destructuring_declaration(self, node: ASTNode) -> None:
        source, pattern = node.children[0], node.children[1]

        def declare(name: str, value: Cell | None) -> None:
            if self.is_local:
                self.scopes[-1][1][name] = value
            else:
                self.initialize(self.home.current_scope.lookup(name), value, node)

        self.destructure(source, pattern, declare)

    def _destructuring_assignment(self, node: ASTNode, *, statement: bool = False) -> None:
        source, pattern = node.children[0], node.children[1]

        def assign(name: str, value: Cell | None) -> None:
            self.assign_name(name, value, node, self.pattern_symbols.get(name), always=statement)

        self.pattern_symbols = {
            str(part.value): part.metadata.get("resolved_symbol") for part in self.program.nodes(pattern)
        }
        self.destructure(source, pattern, assign)

    def destructure(self, source: ASTNode, pattern: ASTNode, bind: Callable[[str, Cell | None], None]) -> None:
        for part, value in self.sources(source, pattern):
            self.bind_pattern(part, value, bind)

    def sources(self, source: ASTNode, pattern: ASTNode) -> list[tuple[ASTNode, Cell | None]]:
        """The value of each part of a pattern, when the source is written as a tuple of the same shape."""
        plain = {ASTType.IDENTIFIER_PATTERN, ASTType.WILDCARD_PATTERN, ASTType.TUPLE_PATTERN}
        if (
            source.type == ASTType.TUPLE_LITERAL
            and pattern.type == ASTType.TUPLE_PATTERN
            and len(source.children) == len(pattern.children)
            and all(part.type in plain for part in pattern.children)
            and not any(part.type == ASTType.SPREAD_EXPRESSION for part in source.children)
        ):
            # Every value is read before any name changes, as in a swap.
            found = [self.sources(value, part) for value, part in zip(source.children, pattern.children, strict=True)]
            return [item for items in found for item in items]
        return [(pattern, self.expression(source))]

    def bind_pattern(self, pattern: Any, value: Cell | None, bind: Callable[[str, Cell | None], None]) -> None:
        """Bind the names of a pattern to the value that it matches, or to its parts."""
        if isinstance(pattern, (list, tuple)):
            for part in pattern:
                self.bind_pattern(part, value, bind)
        if not isinstance(pattern, ASTNode):
            return
        if pattern.type in {ASTType.IDENTIFIER_PATTERN, ASTType.IDENTIFIER, ASTType.BINDING_PATTERN}:
            bind(str(pattern.value), value.stored() if value is not None else None)
        elif pattern.type == ASTType.REST_PATTERN:
            rest = Cell()
            join(rest.field(ELEMENT), value)
            bind(str(pattern.value), rest if value is not None else None)
        nested = {ASTType.TUPLE_PATTERN, ASTType.LIST_PATTERN, ASTType.STRUCT_PATTERN}
        if pattern.type in nested and value is not None:
            value = value.field(ELEMENT)
        for part in pattern.children:
            self.bind_pattern(part, value, bind)

    def _conditional_statement(self, node: ASTNode) -> None:
        for arm in node.children:
            if isinstance(arm.value, ASTNode):
                self.expression(arm.value)
            self.block(arm.children)

    def _loop_statement(self, node: ASTNode) -> None:
        if isinstance(node.value, ASTNode):
            self.expression(node.value)
        self.block(node.children)

    def _for_statement(self, node: ASTNode) -> None:
        count = len(node.value)
        source = node.children[count]
        value = self.expression(source)
        self.consume(value, source, source)
        element = value.field(ELEMENT) if value is not None else None
        names = {str(target.value): element for target in node.value}
        if count == 2 and not isinstance(self.type_of(source), MapType):
            names[str(node.value[0].value)] = None
        self.block(node.children[count + 1 :], names)

    def _try_statement(self, node: ASTNode) -> None:
        self.caught.append(Cell())
        self.block(node.value)
        error = self.caught.pop()
        for clause in node.children:
            names: dict[str, Cell | None] = {}
            self.bind_pattern(clause.value, error, names.__setitem__)
            self.block(clause.children, names)

    def _try_expression(self, node: ASTNode) -> Cell | None:
        """`value?` gives the value, or leaves the function or the `try` with the error."""
        value = self.expression(node.children[0])
        join(self.caught[-1] if self.caught else self.frame.result, value)
        return value

    def _return_statement(self, node: ASTNode) -> None:
        for child in node.children:
            join(self.frame.result, self.expression(child))

    def _yield_statement(self, node: ASTNode) -> None:
        for child in node.children:
            value = self.expression(child)
            if node.type == ASTType.YIELD_FROM_STATEMENT and value is not None:
                self.consume(value, child, child)
                value = value.field(ELEMENT)
            join(self.frame.result.field(ELEMENT), value)

    _yield_from_statement = _yield_statement

    def _match_statement(self, node: ASTNode) -> Cell | None:
        subject = self.expression(node.value)
        result = None
        for arm in node.children:
            names: dict[str, Cell | None] = {}
            self.bind_pattern(arm.children[0], subject, names.__setitem__)
            result = join(result, self.block(arm.children[1:], names))
        return result

    _match_expression = _match_statement

    def _unsafe_block(self, node: ASTNode) -> None:
        for child in node.children:
            self.statement(child)

    def _handle_expression(self, node: ASTNode) -> Cell | None:
        clauses = node.children[1:]
        handler: dict[str, set[str]] = {}
        for clause in clauses:
            handler.setdefault(self.home._effect_name(clause.value[0]), set()).add(clause.value[1])
        self.handled.append(handler)
        result = Cell()
        join(result, self.expression(node.children[0]))
        self.handled.pop()
        self.handles.append(result)
        for clause in clauses:
            names: dict[str, Cell | None] = {name: self.unknown() for name in clause.value[2]}
            outer, self.frame.result = self.frame.result, result
            join(result, self.block(clause.children, names))
            self.frame.result = outer
        self.handles.pop()
        return result.find()

    def _abort_expression(self, node: ASTNode) -> None:
        for child in node.children:
            value = self.expression(child)
            join(self.handles[-1] if self.handles else self.frame.result, value)

    def _resume_expression(self, node: ASTNode) -> Cell | None:
        values = [self.expression(child) for child in node.children]
        self.leak(values, node, "gives it to the code that performed the effect, which can change it")
        return self.handles[-1] if self.handles else self.unknown()

    def _perform_expression(self, node: ASTNode) -> Cell | None:
        effect, operation = node.value
        effect = node.metadata.get("resolved_effect", effect)
        if not any(operation in handler.get(effect, ()) for handler in self.handled):
            self.add((EFFECT, effect), node, f"performs '{effect}.{operation}'")
        values = [self.expression(child) for child in node.children]
        self.leak(values, node, f"gives it to the handler of '{effect}.{operation}', which can change it")
        return self.unknown() if self.can_change(self.type_of(node)) else None

    def performs(self, effects: Iterable[str], node: ASTNode, name: str) -> None:
        """Add the effects of a callee that no handler around the call takes."""
        for effect in sorted(effects):
            effect = self.home._effect_name(effect)
            operations = set(self.home._effect_operations.get(effect, ()))
            covered = {operation for handler in self.handled for operation in handler.get(effect, ())}
            if effect != BLOCKING and (not operations or operations != covered):
                self.add((EFFECT, effect), node, f"{self.calls(name)}, which has the effect '{effect}'")

    # Assignments.

    def _assignment_expression(self, node: ASTNode, *, statement: bool = False) -> Cell | None:
        target, *values = node.children
        value = None
        for child in values:
            value = join(value, self.expression(child))
        if target.type == ASTType.IDENTIFIER:
            symbol = target.metadata.get("resolved_symbol")
            self.assign_name(str(target.value), value, node, symbol, always=statement)
        elif target.type == ASTType.CLASS_MEMBER_ACCESS:
            self.assign_member(target, value, node)
        else:
            self.expression(target)
        return value

    def assign_name(self, name: str, value: Cell | None, node: ASTNode, symbol: Any, *, always: bool = False) -> None:
        """Give a name another value. `always` says that the code after this point only runs after it."""
        known, current = self.lookup(name)
        if not known:
            symbol = symbol or self.home.current_scope.lookup(name)
            if isinstance(symbol, VariableSymbol) and not self.program.is_module_variable(symbol, self.home):
                self.add((CAPTURE_WRITE,), node, f"assigns '{name}'")
            elif isinstance(symbol, VariableSymbol):
                variable = self.program.variable(symbol)
                self.add((GLOBAL_WRITE, variable), node, f"assigns the {self.program.variable_name(variable)}")
                join(self.module_variable(symbol, node, write=True), value)
            return
        frame, scope = self.scopes[-1]
        if always and name in scope and frame is self.frame and not self.has_closures:
            # Every later read is after this assignment, so the name no longer means the old value.
            scope[name] = value.stored() if value is not None else None
        elif current is not None:
            join(current, value)

    def _unary_expression(self, node: ASTNode) -> Cell | None:
        if node.value not in {TokenOperator.INCREMENT, TokenOperator.DECREMENT}:
            return self.held(node)
        target = node.children[0]
        # The value of the expression is the one before the step. A junction gets a new one.
        value = self.expression(target)
        if target.type == ASTType.CLASS_MEMBER_ACCESS:
            self.assign_member(target, value, node)
        else:
            self.assign_name(str(target.value), value, node, target.metadata.get("resolved_symbol"))
        return value

    def assign_member(self, target: ASTNode, value: Cell | None, node: ASTNode) -> None:
        symbol = target.metadata.get("resolved_symbol")
        if "module_member" in target.metadata and isinstance(symbol, VariableSymbol):
            self.assign_name("", value, node, symbol)
            return
        holder, name = self.member_holder(target)
        if holder is None:
            holder = self.unknown()
        self.write(holder, node, f"assigns the field '{name}'")
        join(holder.field(name), value)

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
        if kind in PLAIN:
            return Cell()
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

    def held(self, node: ASTNode) -> Cell | None:
        """The values of the parts of a node: the node is one of them, or is new and holds them."""
        parts = [node.value] if isinstance(node.value, ASTNode) else []
        if isinstance(node.value, (list, tuple)):
            parts = [part for part in node.value if isinstance(part, ASTNode)]
        values = [self.expression(part) for part in (*parts, *node.children)]
        result: Cell | None = None
        if node.type in TRANSPARENT:
            for value in values[-2:] if node.type == ASTType.TERNARY_EXPRESSION else values:
                result = join(result, value)
            return result
        result = Cell()
        for child, value in zip((*parts, *node.children), values, strict=True):
            if value is not None:
                spread = child.type == ASTType.SPREAD_EXPRESSION
                join(result.field(ELEMENT), value.field(ELEMENT) if spread else value)
        return result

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
        result = Cell()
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
            self.write(value, node, "reads from an iterator, which moves it", help=help)


__all__ = ["HOLDERS", "PARTS", "PLAIN", "SEPARATE", "TRANSPARENT", "BodyScanner", "Frame"]
