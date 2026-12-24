"""How the names and fields of a body get their values."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from src.analyzer.matrix.elements import matrix_element_context
from src.analyzer.purity.cells import ELEMENT, Cell, join
from src.analyzer.purity.facts import CAPTURE_WRITE, GLOBAL_WRITE
from src.analyzer.symbols import VariableSymbol
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType


class BindingScannerMixin:
    program: Any
    home: Any
    frame: Any
    scopes: list

    def _variable_declaration(self: Any, node: ASTNode) -> None:
        value = self.expression(node.children[0]) if node.children else None
        if value is None and self.can_change(self.type_of(node)):
            value = Cell()
        value = value.stored() if value is not None else None
        if self.is_local:
            self.scopes[-1][1][node.value.name] = value
        else:
            self.initialize(node.metadata.get("declared_symbol"), value, node)

    @property
    def is_local(self: Any) -> bool:
        return self.frame.function is not None or len(self.scopes) > 1

    def initialize(self: Any, symbol: Any, value: Cell | None, node: ASTNode) -> None:
        """Give a module variable its first value, which other variables can hold too."""
        if isinstance(symbol, VariableSymbol) and value is not None:
            variable = self.module_variable(symbol, node, write=True)
            if variable is not None:
                variable.opaque = False
            join(variable, value)

    _constant_declaration = _variable_declaration

    def _destructuring_declaration(self: Any, node: ASTNode) -> None:
        source, pattern = node.children[0], node.children[1]

        def declare(name: str, value: Cell | None) -> None:
            if self.is_local:
                self.scopes[-1][1][name] = value
            else:
                self.initialize(self.home.current_scope.lookup(name), value, node)

        self.destructure(source, pattern, declare)

    def _destructuring_assignment(self: Any, node: ASTNode, *, statement: bool = False) -> None:
        source, pattern = node.children[0], node.children[1]

        def assign(name: str, value: Cell | None) -> None:
            self.assign_name(name, value, node, self.pattern_symbols.get(name), always=statement)

        self.pattern_symbols = {
            str(part.value): part.metadata.get("resolved_symbol") for part in self.program.nodes(pattern)
        }
        self.destructure(source, pattern, assign)

    def destructure(self: Any, source: ASTNode, pattern: ASTNode, bind: Callable[[str, Cell | None], None]) -> None:
        # Every value of a tuple is read before any name changes, as in a swap.
        self.bind_pattern(pattern, self.expression(source), bind)

    def bind_pattern(self: Any, pattern: Any, value: Cell | None, bind: Callable[[str, Cell | None], None]) -> None:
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
        for name, part in zip(self.part_names(pattern), pattern.children, strict=True):
            self.bind_pattern(part, value.field(name) if value is not None and name is not None else value, bind)

    @staticmethod
    def part_names(pattern: ASTNode) -> list[str | None]:
        """The part of a value that each part of a pattern matches, or None when it matches the value itself."""
        parts = pattern.children
        if pattern.type == ASTType.TUPLE_PATTERN and all(part.type != ASTType.REST_PATTERN for part in parts):
            return [str(position) for position in range(len(parts))]
        if pattern.type == ASTType.STRUCT_PATTERN:
            return [str(part.value) for part in parts]
        holds = pattern.type in {ASTType.TUPLE_PATTERN, ASTType.LIST_PATTERN}
        return [ELEMENT if holds else None] * len(parts)

    def _assignment_expression(self: Any, node: ASTNode, *, statement: bool = False) -> Cell | None:
        target, *values = node.children
        value = None
        for child in values:
            value = join(value, self.expression(child))
        operator = node.token.value if node.token is not None else "="
        if operator not in {"=", ":="} and matrix_element_context(self.type_of(node)):
            value = self.new()  # The target gets a new matrix, which shares nothing with the value.
        if target.type == ASTType.IDENTIFIER:
            symbol = target.metadata.get("resolved_symbol")
            self.assign_name(str(target.value), value, node, symbol, always=statement)
        elif target.type == ASTType.CLASS_MEMBER_ACCESS:
            self.assign_member(target, value, node)
        else:
            self.expression(target)
        return value

    def assign_name(
        self: Any, name: str, value: Cell | None, node: ASTNode, symbol: Any, *, always: bool = False
    ) -> None:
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

    def _unary_expression(self: Any, node: ASTNode) -> Cell | None:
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

    def assign_member(self: Any, target: ASTNode, value: Cell | None, node: ASTNode) -> None:
        symbol = target.metadata.get("resolved_symbol")
        if "module_member" in target.metadata and isinstance(symbol, VariableSymbol):
            self.assign_name("", value, node, symbol)
            return
        holder, name = self.member_holder(target)
        if holder is None:
            holder = self.unknown()
        self.write(holder, node, f"assigns the field '{name}'")
        join(holder.field(name), value)


__all__ = ["BindingScannerMixin"]
