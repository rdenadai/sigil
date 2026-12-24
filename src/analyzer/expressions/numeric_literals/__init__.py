"""Semantic analysis for custom numeric literal declarations and uses."""

from __future__ import annotations

from copy import deepcopy

from src.analyzer.base import LITERAL_TYPES, AnalyzerBase
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import NumericLiteralSymbol, SymbolTable
from src.analyzer.types import UnknownType
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType


class NumericLiteralAnalyzerMixin(AnalyzerBase):
    def _validate_numeric_literal_templates(self) -> None:
        for declaration in self._ast.get("body", []):
            if declaration.type != ASTType.LITERAL_DECLARATION:
                continue
            numeric_literals: dict[str, NumericLiteralSymbol] = getattr(self, "numeric_literals", {})
            literal = numeric_literals.get(str(declaration.value))
            if not isinstance(literal, NumericLiteralSymbol) or literal.origin_scope is None:
                continue

            variant_errors: list[SemanticError] = []
            valid_variant = False
            for payload_type, payload_value in (
                (ASTType.INTEGER_LITERAL, "1"),
                (ASTType.FLOAT_LITERAL, "1.0"),
            ):
                payload = ASTNode(type=payload_type, value=payload_value, token=declaration.token)
                use = ASTNode(
                    type=ASTType.CUSTOM_NUMERIC_LITERAL,
                    value=literal.name,
                    children=[payload],
                    token=declaration.token,
                )
                previous_scope = self.current_scope
                previous_literals = numeric_literals
                previous_expected = self._expected_expression_type
                previous_diagnostics = self.diagnostics
                previous_errors = self._error_nodes
                previous_scopes_length = len(self.scopes)
                expansion_stack: list[int] = getattr(self, "_literal_expansion_stack", [])
                known_node_types = self.node_types.copy()
                self.current_scope = SymbolTable(enclosing_scope=literal.origin_scope)
                setattr(self, "numeric_literals", literal.origin_literals)
                self._expected_expression_type = literal.type
                self.diagnostics = []
                self._error_nodes = set()
                expansion_stack.append(id(literal))
                try:
                    expanded = self._expand_numeric_literal(use, literal.conversion, payload)
                    self._declare_wide_literal(expanded, literal.type)
                    analyzed = self._safe_visit(expanded)
                    result_type = self._placed_type(analyzed, literal.type)  # type: ignore[attr-defined]
                    if not isinstance(result_type, UnknownType) and not self._is_assignable(
                        literal.type, result_type, use
                    ):
                        self._raise_error(
                            f"Cannot assign {result_type} to {literal.type}",
                            use,
                            TypeMismatchError,
                            code="E0300",
                        )
                except SemanticError as error:
                    self.diagnostics.append(error)
                finally:
                    expansion_stack.pop()
                    self.current_scope = previous_scope
                    setattr(self, "numeric_literals", previous_literals)
                    self._expected_expression_type = previous_expected
                    diagnostics = self.diagnostics
                    self.diagnostics = previous_diagnostics
                    self._error_nodes = previous_errors
                    del self.scopes[previous_scopes_length:]
                    self.node_types.clear()
                    self.node_types.update(known_node_types)
                if not diagnostics:
                    valid_variant = True
                variant_errors.extend(diagnostics)

            errors = [] if valid_variant else variant_errors[:1]
            previous_diagnostics = self.diagnostics
            for diagnostic in errors:
                if not any(
                    (existing.message, existing.line, existing.column)
                    == (diagnostic.message, diagnostic.line, diagnostic.column)
                    for existing in previous_diagnostics
                ):
                    previous_diagnostics.append(diagnostic)

    def _visit_CustomNumericLiteral(self, node: ASTNode) -> ASTNode:
        suffix = str(node.value)
        numeric_literals: dict[str, NumericLiteralSymbol] = getattr(self, "numeric_literals", {})
        expansion_stack: list[int] = getattr(self, "_literal_expansion_stack", [])
        literal = numeric_literals.get(suffix)
        if literal is None:
            self._raise_error(f"Unknown numeric literal suffix '{suffix}'", node, code="E0361")
            return node
        if literal.origin_scope is None:
            self._raise_error(f"Numeric literal suffix '{suffix}' has no conversion scope", node, code="E0383")
            return node
        if id(literal) in expansion_stack:
            self._raise_error(f"Recursive numeric literal expansion for suffix '{suffix}'", node, code="E0379")

        payload = node.children[0]
        if payload.type not in {ASTType.INTEGER_LITERAL, ASTType.FLOAT_LITERAL}:
            self._raise_error("Custom numeric literal payload must be an integer or float", node, code="E0383")
        payload_type = LITERAL_TYPES[payload.type]
        self._record_type(payload, payload_type)
        validate_range = getattr(self, "_validate_literal_range", None)
        if callable(validate_range):
            range_payload = payload
            if payload.type == ASTType.INTEGER_LITERAL and node.metadata.get("negative_payload"):
                range_payload = ASTNode(
                    type=ASTType.UNARY_EXPRESSION,
                    value=TokenOperator.MINUS,
                    children=[payload],
                    token=node.metadata.get("negative_token", node.token),
                )
                self._record_type(range_payload, payload_type)
            validate_range(payload_type, range_payload, node)

        previous_scope = self.current_scope
        previous_expected = self._expected_expression_type
        self.current_scope = SymbolTable(enclosing_scope=literal.origin_scope)
        setattr(self, "numeric_literals", literal.origin_literals)
        self._expected_expression_type = literal.type
        expansion_stack.append(id(literal))
        try:
            expanded = self._expand_numeric_literal(node, literal.conversion, payload)
            self._declare_wide_literal(expanded, literal.type)
            analyzed = self._safe_visit(expanded)
        finally:
            expansion_stack.pop()
            self.current_scope = previous_scope
            setattr(self, "numeric_literals", numeric_literals)
            self._expected_expression_type = previous_expected

        result_type = self._placed_type(analyzed, literal.type)  # type: ignore[attr-defined]
        if not isinstance(result_type, UnknownType) and not self._is_assignable(literal.type, result_type, node):
            self._raise_error(
                f"Cannot assign {result_type} to {literal.type}",
                node,
                TypeMismatchError,
                code="E0300",
            )
        node.metadata["expanded_expression"] = analyzed
        self._record_type(node, literal.type)
        return node

    def _expand_numeric_literal(self, use: ASTNode, template: ASTNode, payload: ASTNode) -> ASTNode:
        negative = bool(use.metadata.get("negative_payload"))
        negative_token = use.metadata.get("negative_token")

        def replace_placeholders(node: ASTNode) -> ASTNode:
            if node.type == ASTType.NUMERIC_VALUE_PLACEHOLDER:
                value = deepcopy(payload)
                if negative:
                    value.value = f"-{value.value}"
                    value.token = negative_token or use.token
                return value
            copied = ASTNode(
                type=node.type,
                value=(replace_placeholders(node.value) if isinstance(node.value, ASTNode) else deepcopy(node.value)),
                token=node.token,
                metadata=deepcopy(node.metadata),
            )
            copied.children = [
                replace_placeholders(child) if isinstance(child, ASTNode) else child for child in node.children
            ]
            return copied

        return replace_placeholders(template)

    def _visit_NumericValuePlaceholder(self, node: ASTNode) -> ASTNode:
        self._raise_error("'$value' is only valid inside a literal declaration", node, code="E0371")
        return node


__all__ = ["NumericLiteralAnalyzerMixin"]
