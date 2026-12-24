"""The locals that can be the object under construction, whose fields may not have a value yet."""

from __future__ import annotations

from typing import Any

from src.analyzer.base import AnalyzerBase
from src.analyzer.symbols import VariableSymbol
from src.parser.schema import ASTNode, ASTType


class ReceiverAliasAnalyzerMixin(AnalyzerBase):
    """Rejects a read of a field before the constructor sets it, through any name of the object."""

    def _check_constructor_field_read(self, field: ASTNode) -> None:
        if (
            self._constructor_initialized_fields is not None
            and str(field.value) not in self._constructor_initialized_fields
        ):
            self._raise_error(f"Field '{field.value}' read before constructor initialization", field, code="E0367")

    def _may_be_receiver(self: Any, value: ASTNode, names: frozenset[str] = frozenset()) -> bool:
        """Report whether an expression can evaluate to the object under construction."""
        if value.type == ASTType.IDENTIFIER:
            symbol = self.current_scope.lookup(str(value.value))
            return value.value == "self" or value.value in names or id(symbol) in self._receiver_aliases
        if value.type == ASTType.TERNARY_EXPRESSION:
            condition, *arms = value.children
            if condition.type == ASTType.BOOLEAN_LITERAL:
                arms = arms[:1] if str(condition.value).lower() == "true" else arms[1:]
            return any(self._may_be_receiver(arm, names) for arm in arms)
        if value.type == ASTType.COALESCE_EXPRESSION:
            return any(self._may_be_receiver(child, names) for child in value.children)
        if value.type == ASTType.ASSIGNMENT_EXPRESSION:
            return self._may_be_receiver(value.children[1], names)
        if value.type == ASTType.MATCH_EXPRESSION:
            return any(self._may_be_receiver(arm.children[-1], names) for arm in value.children if arm.children)
        return False

    def _track_receiver_aliases(self: Any, bindings: list[tuple[VariableSymbol, ASTNode | None]]) -> None:
        """Record bindings of the receiver; forget one only when every later read sees the new value."""
        if self._constructor_initialized_fields is None:
            return
        receivers = [value is not None and self._may_be_receiver(value) for _, value in bindings]
        for (symbol, _), receiver in zip(bindings, receivers, strict=True):
            if receiver:
                self._receiver_aliases[id(symbol)] = symbol
            elif self.current_scope.symbols.get(symbol.name) is symbol:
                self._receiver_aliases.pop(id(symbol), None)

    def _track_destructured_receivers(
        self: Any, targets: list[tuple[str, VariableSymbol]], pattern: ASTNode, value: ASTNode
    ) -> None:
        sources = self._destructuring_sources(pattern, value)
        self._track_receiver_aliases([(symbol, sources.get(name)) for name, symbol in targets])

    def _track_loop_receiver_aliases(self: Any, body: list[ASTNode]) -> None:
        """Include bindings that a previous iteration may have pointed at the receiver."""
        if self._constructor_initialized_fields is None:
            return
        nodes = list(body)
        for node in nodes:
            nodes.extend(child for child in node.children if isinstance(child, ASTNode))
            if isinstance(node.value, ASTNode):
                nodes.append(node.value)
        bindings: list[tuple[str, ASTNode]] = []
        for node in nodes:
            if node.type == ASTType.ASSIGNMENT_EXPRESSION and node.children[0].type == ASTType.IDENTIFIER:
                bindings.append((str(node.children[0].value), node.children[1]))
            elif node.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION} and node.children:
                bindings.append((node.value.name, node.children[0]))
            elif node.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}:
                bindings.extend(self._destructuring_sources(node.children[1], node.children[0]).items())
        names: frozenset[str] = frozenset()
        while added := {name for name, value in bindings if name not in names and self._may_be_receiver(value, names)}:
            names |= added
        for name in names:
            symbol = self.current_scope.lookup(name)
            if isinstance(symbol, VariableSymbol):
                self._receiver_aliases[id(symbol)] = symbol

    def _check_constructor_pattern_reads(self: Any, pattern: ASTNode, value: ASTNode) -> None:
        pending = [(pattern, value)]
        while pending:
            selected, source = pending.pop()
            if selected.metadata.get("class_pattern"):
                if self._may_be_receiver(source):
                    for field in selected.children:
                        self._check_constructor_field_read(field)
            elif selected.type == ASTType.TUPLE_PATTERN and source.type == ASTType.TUPLE_LITERAL:
                pending.extend(reversed(list(zip(selected.children, source.children))))
            elif selected.type == ASTType.TUPLE_PATTERN and source.type == ASTType.TERNARY_EXPRESSION:
                pending.extend((selected, child) for child in source.children[1:])
