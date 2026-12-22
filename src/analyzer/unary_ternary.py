"""Semantic analysis for unary and ternary expressions."""

from __future__ import annotations

from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import ClassSymbol, ProtocolSymbol, VariableSymbol
from src.analyzer.types import (
    BOOL,
    BYTE,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    GenericType,
    ProtocolType,
    RecordType,
    UnionType,
    UnknownType,
    common_type,
)
from src.lexer.scanners import decode_integer_literal
from src.lexer.token import TokenKeyword, TokenOperator
from src.parser.schema import ASTNode, ASTType


NUMERIC_TYPES = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}


def signed_integer_literal(node: ASTNode) -> int | None:
    """Return the value of an integer literal behind any number of signs."""
    if node.type == ASTType.INTEGER_LITERAL:
        try:
            return decode_integer_literal(str(node.value))
        except ValueError:
            # The integer visitor reports overflow when it visits this literal.
            return None
    if node.type != ASTType.UNARY_EXPRESSION or node.value not in {TokenOperator.MINUS, TokenOperator.PLUS}:
        return None
    value = signed_integer_literal(node.children[0])
    return -value if value is not None and node.value == TokenOperator.MINUS else value


class UnaryTernaryAnalyzerMixin:
    @staticmethod
    def _run_nodes(nodes, *, lambdas=False):
        """Yield the nodes that run with these statements; lambda bodies run when called."""
        pending = list(nodes)
        while pending:
            current = pending.pop()
            yield current
            if current.type == ASTType.LAMBDA_EXPRESSION and not lambdas:
                continue
            if isinstance(current.value, ASTNode):
                pending.append(current.value)
            elif current.type == ASTType.TRY_STATEMENT and isinstance(current.value, list):
                pending.extend(current.value)
            pending.extend(current.children)

    def _written_names(self, nodes, *, lambdas=False) -> set[str]:
        names = set()
        for current in self._run_nodes(nodes, lambdas=lambdas):
            if current.type == ASTType.DESTRUCTURING_ASSIGNMENT:
                names.update(
                    str(pattern.value)
                    for pattern in self._run_nodes([current.children[1]])
                    if pattern.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN}
                )
            elif current.children and (
                current.type == ASTType.ASSIGNMENT_EXPRESSION
                or current.type == ASTType.UNARY_EXPRESSION
                and current.value in {TokenOperator.INCREMENT, TokenOperator.DECREMENT}
            ):
                if current.children[0].type == ASTType.IDENTIFIER:
                    names.add(str(current.children[0].value))
        return names

    def _written_constant_symbols(self, nodes):
        symbols = (self.current_scope.lookup(name) for name in sorted(self._written_names(nodes)))
        return list({id(symbol): symbol for symbol in symbols if isinstance(symbol, VariableSymbol)}.values())

    def _visit_UnaryExpression(self, node: ASTNode) -> ASTNode:
        if node.metadata.get("negate_custom_payload"):
            operand = node.children[0]
            operand.metadata["negative_payload"] = True
            operand.metadata["negative_token"] = node.token
            value = self._safe_visit(operand)
            return self._record_type(node, self._node_type(value)) and node

        if signed_integer_literal(node) is not None:
            # The magnitude of the smallest int64 only fits once it is negated.
            node.children[0].metadata["signed_literal_operand"] = True
            self._safe_visit(node.children[0])
            return self._record_integer_constant(node)
        operand = self._safe_visit(node.children[0])
        operand_type = self._node_type(operand) if isinstance(operand, ASTNode) else UnknownType()
        if isinstance(operand_type, UnknownType):
            return self._record_type(node, operand_type) and node
        if node.value in {TokenOperator.INCREMENT, TokenOperator.DECREMENT}:
            target = node.children[0]
            if target.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                self._raise_error(
                    "Postfix increment requires mutable assignable target", node, TypeMismatchError, code="E0365"
                )
            if target.type == ASTType.CLASS_MEMBER_ACCESS and target.metadata.get("module_member"):
                module_member = target.metadata.get("resolved_symbol")
                if not isinstance(module_member, VariableSymbol) or not module_member.is_mutable:
                    self._raise_error(
                        "Postfix increment requires mutable target", node, TypeMismatchError, code="E0366"
                    )
            if target.type == ASTType.CLASS_MEMBER_ACCESS and target.children and target.children[0].children:
                self._raise_error(
                    "Postfix increment requires mutable assignable target", node, TypeMismatchError, code="E0365"
                )
            symbol = self.current_scope.lookup(str(target.value))
            if target.type == ASTType.IDENTIFIER and isinstance(symbol, VariableSymbol) and not symbol.is_mutable:
                self._raise_error("Postfix increment requires mutable target", node, TypeMismatchError, code="E0366")
            if target.type == ASTType.CLASS_MEMBER_ACCESS and target.children:
                receiver_type = symbol.type if isinstance(symbol, VariableSymbol) else None
                record_type = receiver_type.base if isinstance(receiver_type, GenericType) else receiver_type
                if isinstance(record_type, RecordType):
                    self._raise_error(
                        "Postfix increment requires mutable target", node, TypeMismatchError, code="E0366"
                    )
                protocol_type = (
                    receiver_type.base
                    if isinstance(receiver_type, GenericType) and isinstance(receiver_type.base, ProtocolType)
                    else receiver_type
                )
                if isinstance(protocol_type, ProtocolType):
                    if isinstance(symbol, VariableSymbol) and not symbol.is_mutable:
                        self._raise_error(
                            "Postfix increment requires mutable target", node, TypeMismatchError, code="E0366"
                        )
                    protocol = self.current_scope.lookup(protocol_type.name)
                    attribute = (
                        protocol.attributes.get(str(target.children[0].value))
                        if isinstance(protocol, ProtocolSymbol)
                        else None
                    )
                    if attribute is not None and not attribute.is_mutable:
                        self._raise_error(
                            "Postfix increment requires mutable target", node, TypeMismatchError, code="E0366"
                        )
                class_name = (
                    receiver_type.base.name
                    if isinstance(receiver_type, GenericType)
                    else getattr(receiver_type, "name", None)
                )
                class_symbol = self.current_scope.lookup(class_name) if class_name else None
                if isinstance(class_symbol, ClassSymbol):
                    attribute = self._find_attribute(class_symbol, str(target.children[0].value))
                    if attribute is not None and not attribute.is_mutable:
                        self._raise_error(
                            "Postfix increment requires mutable target", node, TypeMismatchError, code="E0366"
                        )
            if operand_type not in NUMERIC_TYPES:
                self._raise_error("Postfix increment requires numeric target", node, TypeMismatchError, code="E0300")
            if target.type == ASTType.IDENTIFIER and isinstance(symbol, VariableSymbol):
                node.metadata["postfix_integer"] = symbol.compile_time_integer
                if symbol.compile_time_integer is not None:
                    delta = 1 if node.value == TokenOperator.INCREMENT else -1
                    self._set_compile_time_integer(symbol, symbol.compile_time_integer + delta)  # type: ignore[attr-defined]
            result_type = operand_type
        elif node.value == TokenKeyword.NOT:
            if operand_type != BOOL:
                self._raise_error("Unary 'not' requires bool", node, TypeMismatchError, code="E0300")
            result_type = BOOL
        elif node.value == TokenOperator.TILDE:
            if operand_type not in {INT8, INT32, INT64}:
                self._raise_error("Unary '~' requires integer operand", node, TypeMismatchError, code="E0300")
            result_type = operand_type
        elif node.value == TokenOperator.MINUS and operand_type == BYTE:
            self._raise_error("Unary '-' requires signed numeric operand", node, TypeMismatchError, code="E0300")
        elif operand_type not in NUMERIC_TYPES:
            self._raise_error(
                f"Unary operator requires numeric operand, got {operand_type}", node, TypeMismatchError, code="E0300"
            )
        else:
            result_type = operand_type
        return self._record_type(node, result_type) and node

    def _visit_ternary_branches(self, node: ASTNode, condition: ASTNode):
        variables = self._written_constant_symbols(node.children[1:])
        before = [symbol.compile_time_integer for symbol in variables]
        true_value = self._safe_visit(node.children[1])
        after_true = [symbol.compile_time_integer for symbol in variables]
        for symbol, value in zip(variables, before, strict=True):
            self._set_compile_time_integer(symbol, value)  # type: ignore[attr-defined]
        false_value = self._safe_visit(node.children[2])
        after_false = [symbol.compile_time_integer for symbol in variables]
        if condition.type == ASTType.BOOLEAN_LITERAL:
            selected = after_true if str(condition.value).lower() == "true" else after_false
        else:
            selected = [left if left == right else None for left, right in zip(after_true, after_false, strict=True)]
        for symbol, value in zip(variables, selected, strict=True):
            self._set_compile_time_integer(symbol, value)  # type: ignore[attr-defined]
        return true_value, false_value

    def _visit_TernaryExpression(self, node: ASTNode) -> ASTNode:
        condition = self._visit_expecting(node.children[0], None)
        if not isinstance(self._node_type(condition), UnknownType) and self._node_type(condition) != BOOL:
            self._raise_error("Ternary condition requires bool", node, TypeMismatchError, code="E0300")
        true_value, false_value = self._visit_ternary_branches(node, condition)
        result_type = common_type(self._node_type(true_value), self._node_type(false_value))
        if result_type == NONE:
            self._raise_error("Ternary result cannot be none", node, TypeMismatchError, code="E0373")
        if isinstance(result_type, UnionType):
            self._raise_error(
                "Union-valued ternaries require generic Union support", node, TypeMismatchError, code="E0381"
            )
        return self._record_type(node, result_type) and node
