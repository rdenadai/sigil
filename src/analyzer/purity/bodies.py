"""Walk an analyzed body and record what it does, for `pure` functions and for calls that must have no effects."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from typing import Any

from src.analyzer.purity.calls import CallScannerMixin
from src.analyzer.purity.cells import ELEMENT, REACHABLE, Cell, Root, join
from src.analyzer.purity.facts import (
    CAPTURE_WRITE,
    GLOBAL_WRITE,
    HANDLER_WRITE,
    MODULE_READ,
    PARAMETER_WRITE,
    Cause,
    Fact,
    Facts,
    outside_parts,
)
from src.analyzer.symbols import FunctionSymbol, VariableSymbol
from src.analyzer.types import (
    COMPLEX,
    IteratorType,
    MapType,
    PrimitiveType,
    RangeType,
    SemanticType,
)
from src.parser.schema import ASTNode, ASTType

PARAMETER = "parameter"
MODULE = "module"
OUTSIDE = "outside"
# The value of these nodes is a value of their children.
TRANSPARENT = frozenset(
    {
        ASTType.TERNARY_EXPRESSION,
        ASTType.TRY_EXPRESSION,
        ASTType.AWAIT_EXPRESSION,
        ASTType.COALESCE_EXPRESSION,
        ASTType.CAST_EXPRESSION,
        ASTType.NAMED_ARGUMENT,
        ASTType.RESUME_EXPRESSION,
        ASTType.ABORT_EXPRESSION,
    }
)
NAMED_FUNCTIONS = frozenset({ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION})
# Declarations inside a module that their own units describe.
SEPARATE = frozenset(
    {
        ASTType.CLASS_DECLARATION,
        ASTType.RECORD_DECLARATION,
        ASTType.PROTOCOL_DECLARATION,
        ASTType.EFFECT_DECLARATION,
        ASTType.LITERAL_DECLARATION,
        ASTType.IMPORT_STATEMENT,
        ASTType.TEST_DECLARATION,
        ASTType.EXTERN_DECLARATION,
        ASTType.MAIN_DECLARATION,
    }
)


def can_change(kind: SemanticType | None) -> bool:
    """Whether a value of a type, or a value inside it, can change."""
    return kind != COMPLEX and not isinstance(kind, (PrimitiveType, RangeType))


def method_name(node: ASTNode) -> str:
    return ASTType(node.type).name.lower()


class Frame:
    """One function of a body: the function itself, or a local function or lambda inside it."""

    def __init__(self, function: Any = None) -> None:
        self.function = function
        self.facts = Facts()
        self.parameters: dict[str, Cell] = {}
        self.result = Cell()
        self.done = False
        self.writes: list[tuple[Cell, Cause]] = []
        self.local_calls: list[tuple[Frame, dict[str, Cell | None], ASTNode, dict[str, SemanticType]]] = []
        self.captured: list[Cell] = []
        self.captured_writes: list[tuple[Cell, Fact]] = []

    def keep(self, root: Root) -> Root | None:
        """Name a root as a caller of this function knows it, or None for an object of an enclosing function."""
        if root.kind != PARAMETER:
            return root
        frame, name = root.owner
        return root._replace(owner=name) if frame is self else None

    def summary(self) -> Facts:
        """The links between objects from outside and the parts of them in the result."""
        links: set[tuple[Root, Root]] = set()
        for cell in {id(part): part for start in self.parameters.values() for part in start.reachable()}.values():
            roots = sorted({root for root in map(self.keep, cell.find().roots) if root is not None}, key=repr)
            links.update((roots[0], other) for other in roots[1:])
        return Facts(self.facts.found, frozenset(links), outside_parts(self.result, self.keep))


class BodyScanner(CallScannerMixin):
    def __init__(self, program: Any, home: Any) -> None:
        self.program = program
        self.home = home
        self.frame = Frame()
        self.frames: list[Frame] = []
        self.functions: dict[int, Frame] = {}
        self.scopes: list[tuple[Frame, dict[str, Cell | None]]] = []
        self.values: dict[int, Cell | None] = {}
        self.has_closures = False
        # The custom literal being expanded; its conversion is code of another place.
        self.literal: ASTNode | None = None
        # The values that must be pure functions, by the id() of the expression.
        self.checked: dict[int, tuple[ASTNode, Cell | None]] = {}

    # Entry points, one for each kind of unit.

    def scan_function(self, function: Any, children: Iterable[ASTNode]) -> Facts:
        frame = self.function_frame(function, children)
        self.finish()
        return frame.summary()

    def scan_statements(self, statements: Iterable[ASTNode], parameters: Iterable[str] = ()) -> Facts:
        """Scan module statements, or the initializers of a class or a record and the defaults of a parameter."""
        frame = self.frame
        self.scopes.append((frame, {name: self.parameter(frame, name) for name in parameters}))
        for statement in statements:
            if statement.type == ASTType.CLASS_ATTRIBUTE:
                value = self.expression(statement.children[0]) if statement.children else None
                join(self.scopes[0][1]["self"].field(statement.value.name), value)  # type: ignore[union-attr]
            elif statement.type not in SEPARATE:
                # A default is one expression, and its value is what the parameter gets.
                join(frame.result, self.statement(statement))
        self.frames.append(frame)
        self.finish()
        return frame.summary()

    def scan_value(self, node: ASTNode) -> Cell | None:
        self.scopes.append((self.frame, {}))
        value = self.expression(node)
        self.frames.append(self.frame)
        self.finish()
        return value

    def parameter(self, frame: Frame, name: str, kind: SemanticType | None = None) -> Cell | None:
        if kind is not None and not can_change(kind):
            return None
        cell = Cell(Root(PARAMETER, (frame, name)), opaque=True)
        frame.parameters[name] = cell
        return cell

    def function_frame(self, function: Any, children: Iterable[ASTNode], kinds: tuple = ()) -> Frame:
        frame = Frame(function)
        self.functions[id(function)] = frame
        outer, self.frame = self.frame, frame
        names = [parameter.name for parameter in function.params]
        scope = {}
        for index, name in enumerate(names):
            scope[name] = self.parameter(frame, name, kinds[index] if index < len(kinds) else None)
        if "self" not in scope and not self.scopes:
            # A method can leave `self` out of its parameters.
            scope["self"] = self.parameter(frame, "self")
        self.scopes.append((frame, scope))
        for statement in children:
            value = self.statement(statement)
            if function.name == "<lambda>":
                join(frame.result, value)
        self.scopes.pop()
        frame.done = True
        self.frame = outer
        self.frames.append(frame)
        return frame

    # Facts.

    def add(self, fact: Fact, node: ASTNode, text: str, callee: Any = None, of: Fact = ()) -> None:
        self.frame.facts.found.setdefault(fact, Cause(self.literal or node, self.home, text, callee, of))

    def write(self, cell: Cell | None, node: ASTNode, text: str, callee: Any = None, of: Fact = ()) -> None:
        if cell is not None:
            self.frame.writes.append((cell, Cause(self.literal or node, self.home, text, callee, of)))

    def finish(self) -> None:
        """Turn writes into facts, once every value that can be the same object has joined."""
        for frame in self.frames:
            for callee, arguments, node, bindings in frame.local_calls:
                self.frame = frame
                facts = callee.facts.promised() if callee.function.is_pure else callee.facts
                self.apply_effects(facts, callee.function, arguments, node, bindings)
                for cell, fact in callee.captured_writes if not callee.function.is_pure else ():
                    self.write(cell, node, self.calls(callee.function.name), callee.function, fact)
            captured = {id(part) for cell in frame.captured for part in cell.reachable()}
            for cell, cause in frame.writes:
                self.classify(frame, cell.find(), cause, captured)

    def classify(self, frame: Frame, cell: Cell, cause: Cause, captured: set[int]) -> None:
        found = frame.facts.found
        for root in sorted(cell.roots, key=repr):
            if root.kind == MODULE:
                if cause.callee is None:
                    name = self.program.variable_name(root.owner)
                    cause = replace(cause, text=f"changes the {name}")
                found.setdefault((GLOBAL_WRITE, root.owner), cause)
            elif root.kind == OUTSIDE:
                found.setdefault((HANDLER_WRITE,), cause)
            elif (own := frame.keep(root)) is not None:
                found.setdefault((PARAMETER_WRITE, own.owner, own.path), cause)
        if id(cell) in captured:
            fact = (CAPTURE_WRITE,)
            found.setdefault(fact, cause)
            frame.captured_writes.append((cell, fact))

    # Names.

    def lookup(self, name: str) -> tuple[bool, Cell | None]:
        for frame, scope in reversed(self.scopes):
            if name in scope:
                cell = scope[name]
                if frame is not self.frame and cell is not None:
                    self.frame.captured.append(cell)
                return True, cell
        return False, None

    def module_variable(self, symbol: VariableSymbol, node: ASTNode, *, write: bool = False) -> Cell | None:
        owner = self.program.variable(symbol)
        if not write:
            self.add((MODULE_READ, owner), node, f"reads the {self.program.variable_name(owner)}")
        if not can_change(symbol.type):
            return None
        functions = self.program.initial_functions(symbol)
        return Cell(Root(MODULE, owner, (REACHABLE,)), functions=functions, opaque=not functions)

    def named(self, symbol: Any, node: ASTNode) -> Cell | None:
        if isinstance(symbol, VariableSymbol):
            return self.module_variable(symbol, node)
        if isinstance(symbol, FunctionSymbol):
            return Cell.of_function(self.function_target(symbol))
        return None

    def function_target(self, symbol: FunctionSymbol) -> Any:
        declaration = symbol.declaration
        frame = self.functions.get(id(declaration.value)) if isinstance(declaration, ASTNode) else None
        return frame or symbol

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
        visit: Callable[[ASTNode], Cell | None] | None = getattr(self, f"_{method_name(node)}", None)
        return visit(node) if visit is not None else self.expression(node)

    def _function_declaration(self, node: ASTNode) -> None:
        if not self.scopes or self.frame.function is None:
            return None  # A function of the module has its own unit.
        self.has_closures = True
        symbol = self.type_of(node)
        frame = self.function_frame(node.value, node.children, getattr(symbol, "parameters", ()))
        self.scopes[-1][1][node.value.name] = Cell(functions=(frame,))
        return None

    def _decorator(self, node: ASTNode) -> None:
        self.expression(node.value)
        for child in node.children:
            if child.type in {ASTType.FUNCTION_DECLARATION, ASTType.DECORATOR}:
                self.statement(child)
        target = node
        while target.type == ASTType.DECORATOR:
            target = target.children[0]
        if self.frame.function is not None and target.type == ASTType.FUNCTION_DECLARATION:
            # The name means what the decorator returns, which only its type describes.
            self.scopes[-1][1][target.value.name] = Cell(opaque=True)

    def _variable_declaration(self, node: ASTNode) -> None:
        value = self.expression(node.children[0]) if node.children else None
        if value is None and can_change(self.type_of(node)):
            value = Cell()
        value = value.stored() if value is not None else None
        if self.frame.function is not None or len(self.scopes) > 1:
            self.scopes[-1][1][node.value.name] = value

    _constant_declaration = _variable_declaration

    def _destructuring_declaration(self, node: ASTNode) -> None:
        source, pattern = node.children[0], node.children[1]
        self.destructure(source, pattern, self.scopes[-1][1].__setitem__)

    def _destructuring_assignment(self, node: ASTNode) -> None:
        source, pattern = node.children[0], node.children[1]

        def assign(name: str, value: Cell | None) -> None:
            self.assign_name(name, value, node, self.pattern_symbols.get(name))

        self.pattern_symbols = {
            str(part.value): part.metadata.get("resolved_symbol") for part in self.program.nodes(pattern)
        }
        self.destructure(source, pattern, assign)

    def destructure(self, source: ASTNode, pattern: ASTNode, bind: Callable[[str, Cell | None], None]) -> None:
        plain = {ASTType.IDENTIFIER_PATTERN, ASTType.WILDCARD_PATTERN, ASTType.TUPLE_PATTERN}
        if (
            source.type == ASTType.TUPLE_LITERAL
            and pattern.type == ASTType.TUPLE_PATTERN
            and len(source.children) == len(pattern.children)
            and all(part.type in plain for part in pattern.children)
            and not any(part.type == ASTType.SPREAD_EXPRESSION for part in source.children)
        ):
            for value, part in zip(source.children, pattern.children, strict=True):
                self.destructure(value, part, bind)
            return
        self.bind_pattern(pattern, self.expression(source), bind)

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
            value = self.elements(value)
        for part in pattern.children:
            self.bind_pattern(part, value, bind)

    def elements(self, value: Cell) -> Cell:
        """Everything directly inside a value, whatever name leads to it."""
        part = value.field(ELEMENT)
        for field in list(value.find().fields.values()):
            join(part, field)
        return part.find()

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
        self.block(node.value)
        for clause in node.children:
            names: dict[str, Cell | None] = {}
            self.bind_pattern(clause.value, Cell(), names.__setitem__)
            self.block(clause.children, names)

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
        result = self.expression(node.children[0])
        for clause in node.children[1:]:
            names: dict[str, Cell | None] = {name: self.from_handler() for name in clause.value[2]}
            outer, self.frame.result = self.frame.result, Cell()
            value = self.block(clause.children, names)
            result = join(join(result, value), self.frame.result)
            self.frame.result = outer
        return result

    def from_handler(self) -> Cell:
        """A value that crosses between a computation and its handler, so either side can still hold it."""
        return Cell(Root(OUTSIDE, "", (REACHABLE,)), opaque=True)

    def _perform_expression(self, node: ASTNode) -> Cell | None:
        for child in node.children:
            self.expression(child)
        return self.from_handler() if can_change(self.type_of(node)) else None

    # Assignments.

    def _assignment_expression(self, node: ASTNode) -> Cell | None:
        target, *values = node.children
        value = None
        for child in values:
            value = join(value, self.expression(child))
        if target.type == ASTType.IDENTIFIER:
            self.assign_name(str(target.value), value, node, target.metadata.get("resolved_symbol"))
        elif target.type == ASTType.CLASS_MEMBER_ACCESS:
            self.assign_member(target, value, node)
        else:
            self.expression(target)
        return value

    def assign_name(self, name: str, value: Cell | None, node: ASTNode, symbol: Any) -> None:
        known, current = self.lookup(name)
        if not known:
            symbol = symbol or self.home.current_scope.lookup(name)
            if isinstance(symbol, VariableSymbol):
                variable = self.program.variable(symbol)
                self.add((GLOBAL_WRITE, variable), node, f"assigns the {self.program.variable_name(variable)}")
                join(self.module_variable(symbol, node, write=True), value)
            return
        frame, scope = self.scopes[-1]
        if name in scope and frame is self.frame and not self.has_closures:
            # Every later read is after this assignment, so the name no longer means the old value.
            scope[name] = value.stored() if value is not None else None
        elif current is not None:
            join(current, value)

    def assign_member(self, target: ASTNode, value: Cell | None, node: ASTNode) -> None:
        symbol = target.metadata.get("resolved_symbol")
        if "module_member" in target.metadata and isinstance(symbol, VariableSymbol):
            self.assign_name("", value, node, symbol)
            return
        holder, name = self.member_holder(target)
        if holder is None:
            return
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
        kind = node.type
        if kind == ASTType.IDENTIFIER:
            known, value = self.lookup(str(node.value))
            if known:
                return value
            symbol = node.metadata.get("resolved_symbol") or self.home.current_scope.lookup(str(node.value))
            return self.named(symbol, node)
        if kind == ASTType.LAMBDA_EXPRESSION:
            self.has_closures = True
            if self.frame.function is None and len(self.scopes) == 1:
                self.program.register_lambda(node, self.home)
            parameters = getattr(self.type_of(node), "parameters", ())
            return Cell.of_function(self.function_frame(node.value, node.children, parameters))
        visit = getattr(self, f"_{method_name(node)}", None)
        if visit is not None:
            return visit(node)
        return self.other(node)

    def other(self, node: ASTNode) -> Cell | None:
        """An operator, a literal, or another node whose value is new, except for what it holds."""
        parts = [node.value] if isinstance(node.value, ASTNode) else []
        if isinstance(node.value, (list, tuple)):
            parts = [part for part in node.value if isinstance(part, ASTNode)]
        values = [self.expression(part) for part in (*parts, *node.children)]
        if node.type in TRANSPARENT:
            if node.type == ASTType.TERNARY_EXPRESSION:
                values = values[-2:]
            result = None
            for value in values:
                result = join(result, value)
            return result
        if not can_change(self.type_of(node)):
            return None
        result = Cell()
        for child, value in zip((*parts, *node.children), values, strict=True):
            if value is not None:
                spread = child.type == ASTType.SPREAD_EXPRESSION
                join(result.field(ELEMENT), value.field(ELEMENT) if spread else value)
        return result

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
            else:
                join(result.field(str(child.value)), value)
        self.record_defaults(node)
        return result

    def consume(self, value: Cell | None, source: ASTNode, node: ASTNode) -> None:
        if isinstance(self.type_of(source), IteratorType):
            self.write(value, node, "reads from an iterator, which moves it")


__all__ = ["BodyScanner", "Frame", "can_change"]
