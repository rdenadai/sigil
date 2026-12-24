"""Type tests and patterns on a protocol value: they name the record or class that the value can hold."""

from __future__ import annotations

from typing import Any

from src.analyzer.expressions.comparisons import is_protocol_value
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import ClassSymbol, RecordSymbol
from src.analyzer.type_system.rows import is_row_type
from src.analyzer.types import ClassType, EnumType, GenericType, RecordType, SemanticType, UnknownType
from src.parser.schema import ASTNode


def hides_type(subject: SemanticType) -> bool:
    """Tell whether a value has a protocol type. The type of a row is hidden for good."""
    return is_protocol_value(subject) and not is_row_type(subject)


def _advice(selected: SemanticType, subject: SemanticType) -> str:
    if isinstance(selected.base if isinstance(selected, GenericType) else selected, EnumType):
        return f"Keep the {selected} in a field of a record, and test for the record"
    return f"Test for a class or a record that conforms to {selected if is_protocol_value(selected) else subject}"


class ProtocolTestMixin:
    """Resolve the type in ``value is T``, ``n: T`` and ``T { ... }`` when the subject is a protocol value."""

    def _resolve_held_type(self: Any, type_node: ASTNode, subject: SemanticType, node: ASTNode) -> SemanticType:
        """Return the record or class type that a test on a protocol value names."""
        selected = self._pattern_type(type_node, subject)
        if isinstance(selected, UnknownType):
            return selected
        base = selected.base if isinstance(selected, GenericType) else selected
        place = type_node if type_node.token is not None else node
        if not isinstance(base, (ClassType, RecordType)):
            self._raise_error(
                f"A value of protocol {subject} cannot be tested for {selected}",
                place,
                TypeMismatchError,
                code="E0322",
                note="A protocol value holds an object of a class, or a record",
                help=_advice(selected, subject),
            )
        self._require_type_arguments(selected, place)
        try:
            self._is_assignable(subject, selected, node)
        except SemanticError as error:
            self._raise_error(
                f"A value of protocol {subject} never holds {selected}",
                place,
                TypeMismatchError,
                code="E0322",
                note=error.message,
                help=f"Test for a type that conforms to {subject}",
            )
        # Code generation declares the classes that a module names, and a test can be the only place.
        self._record_type(type_node, selected)
        return selected

    def _require_type_arguments(self: Any, selected: SemanticType, node: ASTNode) -> None:
        symbol = self.current_scope.lookup(selected.name) or self._lookup_symbol_by_codegen_name(selected.name)
        parameters = getattr(symbol, "type_parameters", ())
        if parameters and not isinstance(selected, GenericType):
            self._raise_error(
                f"The test for '{symbol.name}' needs its type arguments",
                node,
                TypeMismatchError,
                code="E0322",
                note="A protocol value does not say which ones to use",
                help=f"Write them, such as `{symbol.name}[{', '.join(['int32'] * len(parameters))}]`, "
                f"or `{symbol.name} {{ ... }}: {symbol.name}[...]` in a pattern",
            )

    def _held_pattern_type(self: Any, pattern: ASTNode, subject: SemanticType) -> SemanticType:
        """Return the type that a record or class pattern names."""
        symbol = self.current_scope.lookup(str(pattern.value))
        if not isinstance(symbol, (ClassSymbol, RecordSymbol)):
            self._raise_error(f"Unknown record or class '{pattern.value}'", pattern, code="E0361")
        named = ASTNode("Identifier", pattern.value, token=pattern.token)
        self._require_type_arguments(symbol.type, pattern)
        return self._resolve_held_type(named, subject, pattern)


__all__ = ["ProtocolTestMixin", "hides_type"]
