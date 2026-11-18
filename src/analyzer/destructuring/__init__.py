"""Semantic analysis of destructuring declarations."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.analyzer.symbols import FunctionSymbol, RecordSymbol, VariableSymbol, qualified_codegen_name
from src.analyzer.types import NONE, GenericType, RecordType, SemanticType, TupleType
from src.parser.schema import ASTNode, ASTType

if TYPE_CHECKING:
    from src.analyzer.analyzer import SemanticAnalyzer


class DestructuringAnalyzerMixin:
    @staticmethod
    def _known_ordered_comparison(left, right, operator):
        if left is None or right is None:
            return None
        op = getattr(operator, "value", operator)
        return {"<": left < right, "<=": left <= right, ">": left > right, ">=": left >= right}.get(op)

    def _visit_DestructuringDeclaration(self: SemanticAnalyzer, node: ASTNode) -> None:  # type: ignore[misc]
        value, pattern = node.children
        errors_before = len(self.diagnostics)
        value = self._safe_visit(value)
        node.children[0] = value
        if len(self.diagnostics) != errors_before:
            return
        if self._contains_unknown(self._node_type(value)):
            self._raise_error("Inferred value has no concrete type (Unknown)", node)
        if self._destructuring_has_void(self._node_type(value)):
            self._raise_error("Destructuring None requires a concrete type", node)
        self._validate_destructuring_literals(value, node)
        bindings: dict[str, tuple[SemanticType, ASTNode]] = {}
        self._destructuring_bindings(pattern, self._node_type(value), bindings)
        constants = self._destructuring_constant_values(pattern, value)
        for name, (binding_type, leaf) in bindings.items():
            if self.current_scope.contains_local(name):
                existing = self.current_scope.lookup(name)
                if not (isinstance(existing, FunctionSymbol) and existing.is_builtin):
                    self._raise_error(f"Variable '{name}' already declared in this scope", leaf)
        for name, (binding_type, leaf) in bindings.items():
            symbol = VariableSymbol(
                name,
                binding_type,
                value=value.value if pattern.type == ASTType.IDENTIFIER_PATTERN else None,
                compile_time_integer=constants.get(name),
                is_mutable=True,
                is_initialized=True,
            )
            if not self._function_return_types:
                symbol.codegen_name = qualified_codegen_name(getattr(self, "_module_namespace", None), name)
            self.current_scope.define(name, symbol)
        node.metadata["destructuring_names"] = tuple(bindings)

    def _destructuring_constant_values(self: SemanticAnalyzer, pattern: ASTNode, value: ASTNode) -> dict[str, int]:  # type: ignore[misc]
        if pattern.type == ASTType.IDENTIFIER_PATTERN:
            number = (
                value.metadata.get("destructuring_integer")
                if "destructuring_integer" in value.metadata
                else self._constant_integer(value)
            )
            return {str(pattern.value): number} if number is not None else {}
        constants: dict[str, int] = {}
        if pattern.type == ASTType.TUPLE_PATTERN and value.type == ASTType.TUPLE_LITERAL:
            for child, item in zip(pattern.children, value.children):
                constants.update(self._destructuring_constant_values(child, item))
        return constants

    def _predeclare_destructuring_constants(self: SemanticAnalyzer, pattern: ASTNode, value: ASTNode) -> dict[str, int]:  # type: ignore[misc]
        if value.type == ASTType.LAMBDA_EXPRESSION:
            return {}
        if value.type == ASTType.CHAINED_COMPARISON_EXPRESSION:
            previous = None
            continuation: bool | None = True
            for index, child in enumerate(value.children):
                if continuation is False:
                    break
                before = self._top_level_compile_time_values.copy() if continuation is None else None
                self._predeclare_destructuring_constants(ASTNode(type=ASTType.WILDCARD_PATTERN), child)
                current = self._constant_integer(child)
                if before is not None:
                    merged = {
                        name: number
                        for name, number in before.items()
                        if self._top_level_compile_time_values.get(name) == number
                    }
                    self._top_level_compile_time_values.clear()
                    self._top_level_compile_time_values.update(merged)
                if index:
                    result = self._known_ordered_comparison(previous, current, value.value[index - 1])
                    continuation = (
                        False if result is False else None if continuation is None or result is None else True
                    )
                previous = current
            return {}
        if value.type == ASTType.TERNARY_EXPRESSION:
            self._predeclare_destructuring_constants(ASTNode(type=ASTType.WILDCARD_PATTERN), value.children[0])
            if value.children[0].type == ASTType.BOOLEAN_LITERAL:
                selected = 1 if str(value.children[0].value).lower() == "true" else 2
                self._predeclare_destructuring_constants(
                    ASTNode(type=ASTType.WILDCARD_PATTERN), value.children[selected]
                )
            else:
                before = self._top_level_compile_time_values.copy()
                self._predeclare_destructuring_constants(ASTNode(type=ASTType.WILDCARD_PATTERN), value.children[1])
                after_true = self._top_level_compile_time_values.copy()
                self._top_level_compile_time_values.clear()
                self._top_level_compile_time_values.update(before)
                self._predeclare_destructuring_constants(ASTNode(type=ASTType.WILDCARD_PATTERN), value.children[2])
                merged = {
                    name: number
                    for name, number in after_true.items()
                    if self._top_level_compile_time_values.get(name) == number
                }
                self._top_level_compile_time_values.clear()
                self._top_level_compile_time_values.update(merged)
            return {}
        if value.type == ASTType.TUPLE_LITERAL:
            constants: dict[str, int] = {}
            patterns = pattern.children if pattern.type == ASTType.TUPLE_PATTERN else ()
            for index, item in enumerate(value.children):
                child = patterns[index] if index < len(patterns) else ASTNode(type=ASTType.WILDCARD_PATTERN)
                constants.update(self._predeclare_destructuring_constants(child, item))
            return constants
        for child in value.children:
            self._predeclare_destructuring_constants(ASTNode(type=ASTType.WILDCARD_PATTERN), child)
        if value.type == ASTType.ASSIGNMENT_EXPRESSION and len(value.children) == 2:
            target, right = value.children
            if target.type == ASTType.IDENTIFIER:
                number = self._constant_integer(right) if value.token and value.token.value in {"=", ":="} else None
                self._top_level_compile_time_values.pop(str(target.value), None)
                if number is not None:
                    self._top_level_compile_time_values[str(target.value)] = number
                    self._predeclare_unknown_names.discard(str(target.value))
                else:
                    self._predeclare_unknown_names.add(str(target.value))
        if pattern.type == ASTType.IDENTIFIER_PATTERN and value.type == ASTType.IDENTIFIER:
            name = str(value.value)
            if name in self._top_level_compile_time_values:
                return {str(pattern.value): self._top_level_compile_time_values[name]}
        return self._destructuring_constant_values(pattern, value)

    def _validate_destructuring_literals(self: SemanticAnalyzer, value: ASTNode, node: ASTNode) -> None:  # type: ignore[misc]
        if value.type == ASTType.TUPLE_LITERAL:
            for child in value.children:
                self._validate_destructuring_literals(child, node)
        else:
            snapshot = (value.metadata["destructuring_integer"],) if "destructuring_integer" in value.metadata else None
            self._validate_literal_range(self._node_type(value), value, node, integer_snapshot=snapshot)

    @staticmethod
    def _destructuring_has_void(semantic_type: SemanticType) -> bool:
        return semantic_type == NONE or (
            isinstance(semantic_type, TupleType)
            and any(DestructuringAnalyzerMixin._destructuring_has_void(item) for item in semantic_type.elements)
        )

    def _destructuring_bindings(  # type: ignore[misc]
        self: SemanticAnalyzer,
        pattern: ASTNode,
        subject_type: SemanticType,
        bindings: dict[str, tuple[SemanticType, ASTNode]],
    ) -> None:
        self._record_type(pattern, subject_type)
        if pattern.type == ASTType.WILDCARD_PATTERN or pattern.value == "_":
            return
        if pattern.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN}:
            name = str(pattern.value)
            if name in bindings:
                self._raise_error(f"Pattern name '{name}' is bound more than once", pattern)
            bindings[name] = (subject_type, pattern)
            return
        if pattern.type == ASTType.TUPLE_PATTERN:
            rest = bool(pattern.children and pattern.children[-1].type == ASTType.REST_PATTERN)
            prefix = len(pattern.children) - int(rest)
            if (
                not isinstance(subject_type, TupleType)
                or subject_type.variadic
                or (len(subject_type.elements) < prefix if rest else len(subject_type.elements) != prefix)
            ):
                self._raise_error("Tuple pattern does not match subject tuple", pattern)
                return
            for child, child_type in zip(pattern.children[:prefix], subject_type.elements[:prefix], strict=True):
                self._destructuring_bindings(child, child_type, bindings)
            if rest:
                self._destructuring_bindings(pattern.children[-1], TupleType(subject_type.elements[prefix:]), bindings)
            return
        if pattern.type == ASTType.STRUCT_PATTERN:
            record = self.current_scope.lookup(str(pattern.value))
            base = subject_type.base if isinstance(subject_type, GenericType) else subject_type
            if not isinstance(record, RecordSymbol) or not isinstance(base, RecordType) or record.type != base:
                self._raise_error("Record pattern does not match subject", pattern)
                return
            substitutions = (
                dict(zip(record.type_parameters, subject_type.arguments, strict=True))
                if isinstance(subject_type, GenericType)
                else {}
            )
            seen = set()
            for field in pattern.children:
                name = str(field.value)
                if name in seen:
                    self._raise_error(f"Record field '{name}' appears more than once", field)
                seen.add(name)
                attribute = record.fields.get(name)
                if attribute is None:
                    self._raise_error(f"Unknown record field '{name}'", field)
                    continue
                self._destructuring_bindings(
                    field.children[0], self._substitute_type(attribute.type, substitutions), bindings
                )
