"""Semantic visitors for names, literals, and binary operators."""

from __future__ import annotations

import ast
from typing import NoReturn

from src.analyzer.base import LITERAL_TYPES, AnalyzerBase
from src.analyzer.comptime import UNKNOWN_INTEGER, merged_integer
from src.analyzer.expressions.comparisons import (
    IDENTITY_OPERATORS,
    MEMBERSHIP_OPERATORS,
    comparison_type,
    membership_targets,
    protocol_membership_element,
    supports_identity,
)
from src.analyzer.expressions.literal_operands import LiteralOperandAnalyzerMixin, is_literal_operand
from src.analyzer.expressions.numeric_literals import NumericLiteralAnalyzerMixin
from src.analyzer.float_range import fits_float, float_value
from src.lexer.scanners import decode_char_literal, decode_string_value
from src.analyzer.expressions.field_targets import FieldTargetAnalyzerMixin
from src.analyzer.expressions.members import MemberExpressionAnalyzerMixin
from src.analyzer.expressions.templates import StringTemplateAnalyzerMixin
from src.analyzer.expressions.arithmetic import ArithmeticAnalyzerMixin
from src.analyzer.expressions.cloning import CloneAnalyzerMixin
from src.analyzer.expressions.static_values import StaticValueAnalyzerMixin
from src.analyzer.expressions.equality import EqualityAnalyzerMixin
from src.analyzer.expressions.iteration import IterationAnalyzerMixin
from src.analyzer.expressions.ordering import ORDER_OPERATORS, OrderAnalyzerMixin
from src.analyzer.expressions.text import TextAnalyzerMixin
from src.analyzer.callables import CallableAnalyzerMixin
from src.analyzer.schema import TypeMismatchError
from src.analyzer.unary_ternary import UnaryTernaryAnalyzerMixin, signed_integer_literal
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, EnumSymbol, RecordSymbol, RefinementSymbol, VariableSymbol
from src.analyzer.open_types import close_type, is_open
from src.analyzer.types import (
    BOOL,
    BYTE,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    TO_BASE,
    UNKNOWN,
    EnumType,
    AssociatedType,
    JunctionType,
    MatrixType,
    ResultType,
    SemanticType,
    TypeParameterType,
    UnknownType,
    substitute_type,
    promote_numeric,
    is_json,
)
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType
from src.analyzer.expressions.pipes import PipeAnalyzerMixin
from src.analyzer.expressions.assignments import AssignmentAnalyzerMixin
from src.analyzer.expressions.lambdas import LambdaAnalyzerMixin
from src.analyzer.expressions.conversions import ConversionExpressionAnalyzerMixin
from src.analyzer.expressions.calls import CallArgumentAnalyzerMixin


def _is_unicode_scalar(value: int) -> bool:
    return 0 <= value <= 0x10FFFF and not 0xD800 <= value <= 0xDFFF


class ExpressionAnalyzerMixin(
    AssignmentAnalyzerMixin,
    LambdaAnalyzerMixin,
    ConversionExpressionAnalyzerMixin,
    CallArgumentAnalyzerMixin,
    PipeAnalyzerMixin,
    LiteralOperandAnalyzerMixin,
    NumericLiteralAnalyzerMixin,
    MemberExpressionAnalyzerMixin,
    FieldTargetAnalyzerMixin,
    StringTemplateAnalyzerMixin,
    EqualityAnalyzerMixin,
    CloneAnalyzerMixin,
    StaticValueAnalyzerMixin,
    ArithmeticAnalyzerMixin,
    OrderAnalyzerMixin,
    IterationAnalyzerMixin,
    TextAnalyzerMixin,
    UnaryTernaryAnalyzerMixin,
    CallableAnalyzerMixin,
    AnalyzerBase,
):
    """Expression visitors mixed into ``SemanticAnalyzer``."""

    def _unbound_associated_type(self, semantic_type: SemanticType) -> AssociatedType | None:
        if isinstance(semantic_type, AssociatedType):
            return semantic_type
        if is_json(semantic_type):
            return None
        for attribute in ("inner", "element", "key", "value", "returns"):
            nested = getattr(semantic_type, attribute, None)
            if isinstance(nested, SemanticType):
                found = self._unbound_associated_type(nested)
                if found is not None:
                    return found
        for attribute in ("parameters", "elements", "arguments"):
            for nested in getattr(semantic_type, attribute, ()):
                if isinstance(nested, SemanticType):
                    found = self._unbound_associated_type(nested)
                    if found is not None:
                        return found
        for _, nested in getattr(semantic_type, "associated_bindings", ()):
            found = self._unbound_associated_type(nested)
            if found is not None:
                return found
        return None

    def _visit_literal(self, node: ASTNode) -> ASTNode:
        if node.type == ASTType.BYTE_LITERAL:
            try:
                decoded = ast.literal_eval(f"b'{node.value}'")
            except (SyntaxError, ValueError):
                decoded = None
            if not isinstance(decoded, bytes) or len(decoded) != 1:
                self._raise_error("byte literal must decode to exactly one byte", node, code="E0380")
        elif node.type == ASTType.CHAR_LITERAL:
            try:
                decoded = decode_char_literal(str(node.value))
            except ValueError as error:
                self._raise_error(str(error), node, code="E0380")
            if not _is_unicode_scalar(ord(decoded)):
                self._raise_error("char literal must decode to exactly one Unicode scalar", node, code="E0380")
        elif node.type == ASTType.COMPLEX_LITERAL:
            if not fits_float(str(node.value)[:-1], FLOAT64):
                self._raise_error(
                    "Complex literal component is out of range for float64", node, TypeMismatchError, code="E0300"
                )
        elif node.type == ASTType.STRING_LITERAL:
            try:
                decoded = decode_string_value(str(node.value))
                decoded.encode("utf-8")
            except UnicodeError:
                self._raise_error("string literal must contain valid UTF-8 text", node, code="E0380")
            except ValueError as error:
                self._raise_error(f"string literal has an {error}", node, code="E0380")
            else:
                if any(0xD800 <= ord(character) <= 0xDFFF for character in decoded):
                    self._raise_error("string literal cannot contain Unicode surrogates", node, code="E0380")
        elif node.type == ASTType.INTEGER_LITERAL:
            return self._record_integer_constant(node)
        elif node.type == ASTType.FLOAT_LITERAL:
            if not fits_float(str(node.value), FLOAT32):
                self._large_literals.append(node)
            if node.metadata.get("declared_literal_type") == FLOAT64:
                self._record_type(node, FLOAT64)
                return node
        return self._record_type(node, LITERAL_TYPES[node.type]) and node

    def _record_integer_constant(self, node: ASTNode) -> ASTNode:
        """Type a literal, or a signed literal, by whether its value fits ``int32``."""
        number = self._constant_integer(node)
        if number is None or -(2**31) <= number < 2**31:
            return self._record_type(node, INT32) and node
        declared = node.metadata.get("declared_literal_type")
        if declared is not None:
            if node.type == ASTType.INTEGER_LITERAL:
                self._large_literals.append(node)
            return self._record_type(node, declared) and node
        if not -(2**63) <= number < 2**63 and not node.metadata.get("signed_literal_operand"):
            try:
                description = f"Value {number}"
            except ValueError:
                description = "Integer literal"
            self._raise_error(f"{description} out of range for {INT64}", node, code="E0380")
        return self._record_type(node, INT64) and node

    _visit_BooleanLiteral = _visit_literal
    _visit_ByteLiteral = _visit_literal
    _visit_CharLiteral = _visit_literal
    _visit_IntegerLiteral = _visit_literal
    _visit_FloatLiteral = _visit_literal
    _visit_ComplexLiteral = _visit_literal
    _visit_StringLiteral = _visit_literal
    _visit_NoneLiteral = _visit_literal
    _visit_EllipsisLiteral = _visit_literal
    _visit_ObjectLiteral = _visit_literal
    _visit_CallableLiteral = _visit_literal

    def _reject_type_value(self, symbol: object, name: str, node: ASTNode) -> NoReturn:
        construction = {
            ClassSymbol: "(...)",
            RecordSymbol: " { ... }",
            EnumSymbol: ".Variant",
            RefinementSymbol: "(...)",
        }.get(type(symbol))
        self._raise_error(
            f"'{name}' names a type, not a value",
            node,
            TypeMismatchError,
            code="E0300",
            help=f"Write `{name}{construction}` for a value, or `value is {name}` to test one"
            if construction
            else None,
        )

    def _visit_Identifier(self, node: ASTNode) -> ASTNode:
        symbol = self.current_scope.lookup(node.value)
        if symbol is None:
            self._raise_undefined(node)
        node.metadata["resolved_symbol"] = symbol
        if isinstance(symbol, FunctionSymbol):
            if symbol.is_builtin:
                self._raise_error(
                    f"'{node.value}' can only be called: it is not a value",
                    node,
                    code="E0371",
                    help=f"Call `{node.value}(...)`, or give a lambda that calls it",
                )
            self._reject_call_only_value(symbol, node)  # type: ignore[attr-defined]
            if symbol.codegen_name is not None:
                node.metadata["codegen_name"] = symbol.codegen_name
            if isinstance(symbol.declaration, ASTNode):
                if symbol.declaration.metadata.get("local_function"):
                    node.metadata["local_function"] = True
                node.metadata["function_declaration_id"] = id(symbol.declaration)
            if (
                symbol.codegen_name is not None
                and getattr(self, "_literal_expansion_stack", ())
                and not node.metadata.get("local_function")
            ):
                node.metadata["numeric_literal_source_binding"] = True
            if symbol.type_parameters:
                type_arguments = node.metadata.get("type_arguments", ())
                if not type_arguments:
                    self._raise_error(
                        f"Generic function '{node.value}' requires explicit specialization", node, code="E0372"
                    )
                if len(type_arguments) != len(symbol.type_parameters):
                    self._raise_error(
                        f"Function '{node.value}' expects {len(symbol.type_parameters)} type argument(s), "
                        f"got {len(type_arguments)}",
                        node,
                        code="E0372",
                    )
                bindings = self._written_bindings(symbol.type_parameters, type_arguments)  # type: ignore[attr-defined]
                self._validate_type_parameter_bounds(symbol, bindings, node)
                signature = self._substitute_type(symbol.type, bindings)
                if isinstance(symbol.declaration, ASTNode):
                    self._deferred_generic_collection_checks.append((symbol.declaration, bindings, node))
                node.metadata["resolved_type_arguments"] = tuple(bindings[name] for name in symbol.type_parameters)
                node.metadata["specialized_signature"] = signature
                self._record_type(node, signature)
                return node
            if node.metadata.get("type_arguments"):
                self._raise_error(f"Function '{node.value}' is not generic", node, code="E0372")
            self._record_type(node, symbol.type)
            return node
        if node.metadata.get("type_arguments"):
            self._raise_error("Type arguments require a function", node, code="E0372")
        if not isinstance(symbol, VariableSymbol):
            self._reject_handle_type_value(symbol, node)  # type: ignore[attr-defined]
            self._reject_type_value(symbol, str(node.value), node)
        if getattr(symbol, "codegen_name", None) is not None:
            node.metadata["codegen_name"] = symbol.codegen_name
            if getattr(self, "_literal_expansion_stack", ()) and not node.metadata.get("local_function"):
                node.metadata["numeric_literal_source_binding"] = True
        owned_nodes = self._option_inference_nodes.get(id(symbol))
        if owned_nodes is not None:
            owned_nodes.add(id(node))
        self._record_type(node, symbol.type)
        return node

    def _visit_BinaryExpression(self, node: ASTNode) -> ASTNode:
        left = self._safe_visit(node.children[0])
        left_type = self._node_type(left) if isinstance(left, ASTNode) else UNKNOWN
        previous_expected = self._expected_expression_type
        if isinstance(left_type, (EnumType, ResultType)):
            self._expected_expression_type = left_type
        try:
            right = self._safe_visit(node.children[1])
        finally:
            self._expected_expression_type = previous_expected
        right_type = self._node_type(right) if isinstance(right, ASTNode) else UNKNOWN
        if isinstance(left_type, UnknownType) or isinstance(right_type, UnknownType):
            return self._record_type(node, UnknownType("binary operand")) and node

        operator = node.value
        operator_name = operator.value if isinstance(operator, TokenOperator) else str(operator)
        operator_name = operator_name.lower()
        self._validate_literal_divisor(operator_name, right, node)
        result_type = self._binary_result(operator_name, left_type, right_type, node)
        result = ASTNode(
            type=ASTType.BINARY_EXPRESSION,
            value=[left.value, operator.value if isinstance(operator, TokenOperator) else operator, right.value],
            token=node.token,
            children=node.children,
        )
        self._record_type(node, result_type)
        self._record_type(result, result_type)
        return result

    def _validate_literal_divisor(self, operator: str, divisor: ASTNode, node: ASTNode) -> None:
        if operator not in {"/", "//", "%"}:
            return
        value = (
            float_value(str(divisor.value))
            if divisor.type == ASTType.FLOAT_LITERAL
            else signed_integer_literal(divisor)
        )
        if value == 0:
            self._raise_error("Division by zero", node, TypeMismatchError, code="E0380")

    def _visit_ChainedComparisonExpression(self, node: ASTNode) -> ASTNode:
        previous_expected = self._expected_expression_type
        setattr(self, "_expected_expression_type", None)
        try:
            variables = self._written_constant_symbols(node.children)
            operand_types = []
            previous = None
            continuation: bool | None = True
            unknown = False
            for index, operand in enumerate(node.children):
                before = [symbol.compile_time_integer for symbol in variables] if continuation is not True else None
                visited = self._safe_visit(operand)
                operand_types.append(self._node_type(visited))
                current = self._constant_integer(visited)  # type: ignore[attr-defined]
                if before is not None:
                    for symbol, original in zip(variables, before, strict=True):
                        value = symbol.compile_time_integer
                        if continuation is False:
                            value = original
                        elif unknown and None not in (value, original):
                            value = UNKNOWN_INTEGER  # Only a build knows whether the operand runs.
                        else:
                            value = merged_integer(value, original)
                        self._set_compile_time_integer(symbol, value)
                if index:
                    unknown = unknown or UNKNOWN_INTEGER in (previous, current)
                    comparison = self._known_ordered_comparison(previous, current, node.value[index - 1])  # type: ignore[attr-defined]
                    continuation = (
                        False
                        if continuation is False or comparison is False
                        else None
                        if continuation is None or comparison is None
                        else True
                    )
                previous = current
        finally:
            self._expected_expression_type = previous_expected
        operands = list(zip(node.children, operand_types, strict=True))
        chain_type = next(
            (kind for operand, kind in operands if not is_literal_operand(operand)),
            FLOAT32 if FLOAT32 in operand_types else UNKNOWN,
        )
        for index, (operand, _) in enumerate(operands):
            # Two literals side by side do not meet the operand that gives them a type.
            if self._adopt_operand_type(operand, chain_type):
                operand_types[index] = chain_type
        operator_tokens = node.metadata["operator_tokens"]
        for index, operator in enumerate(node.value):
            left_type = operand_types[index]
            right_type = operand_types[index + 1]
            if isinstance(left_type, UnknownType) or isinstance(right_type, UnknownType):
                continue
            comparison = ASTNode(
                type=ASTType.LOGICAL_EXPRESSION,
                value=operator,
                children=node.children[index : index + 2],
                token=operator_tokens[index],
            )
            if left_type != right_type and not isinstance(chain_type, UnknownType):
                # A literal between two operands has one type, so it cannot take the type of each.
                self._raise_error(
                    f"Cannot compare {left_type} with {right_type}", comparison, TypeMismatchError, code="E0300"
                )
            self._binary_result(operator.value, left_type, right_type, comparison)
        self._record_type(node, BOOL)
        return node

    def _binary_result(self, operator: str, left: SemanticType, right: SemanticType, node: ASTNode) -> SemanticType:
        left, right = self._literal_operand_types(node, left, right)
        if operator in {"==", "!="} and left != right:
            left, right = self._compared_literal_types(node, left, right)
        if operator in {"==", "!="} and len(node.children) == 2:
            for child, other in zip(node.children, (right, left), strict=True):
                self._close_literal(child, other)  # type: ignore[attr-defined]
            left, right = close_type(left, right), close_type(right, left)
            if isinstance(left, MatrixType) and isinstance(right, MatrixType):
                left, right = (
                    self._node_type(child) if child.type == ASTType.MATRIX_LITERAL else kind
                    for child, kind in zip(node.children, (left, right), strict=True)
                )
        if left != right and operator in {"==", "!="} | MEMBERSHIP_OPERATORS:
            left, right = substitute_type(left, TO_BASE), substitute_type(right, TO_BASE)
        integers = {BYTE, INT8, INT32, INT64}
        numeric = integers | {FLOAT32, FLOAT64, COMPLEX}
        if operator in {"and", "or"}:
            if left != BOOL or right != BOOL:
                self._raise_error(
                    f"Logical operator '{operator}' requires bool operands", node, TypeMismatchError, code="E0300"
                )
            return BOOL
        if operator in {"==", "!="}:
            wide = None
            self._check_handle_comparison(operator, left, right, node)  # type: ignore[attr-defined]
            if (
                left != right
                and not (left == COMPLEX and right in numeric or right == COMPLEX and left in numeric)
                and (wide := comparison_type(left, right)) is None
            ):
                self._raise_error(
                    f"Cannot compare {left} with {right}",
                    node,
                    TypeMismatchError,
                    code="E0300",
                    note=self._possible_types(left, right),  # type: ignore[attr-defined]
                )
            if wide is not None:
                for operand in node.children:
                    self._widen_literals(operand, wide)
            return BOOL
        if operator in MEMBERSHIP_OPERATORS:
            self._check_handle_comparison(operator, left, right, node)  # type: ignore[attr-defined]
            targets = membership_targets(left, right)
            if targets and not isinstance(self._node_type(node.children[1]), JunctionType):
                self._widen_literals(node.children[0], targets[0][1])
            if not targets and is_open(right):
                return BOOL  # The empty literal gets the error.
            if not targets and self._visit_container_test(node, left, right):
                return BOOL
            if not targets:
                bound = self._type_parameter_bound_type(left.name) if isinstance(left, TypeParameterType) else left
                needle = protocol_membership_element(left, right, self._protocol_closure(bound))  # type: ignore[arg-type]
                if needle is None:
                    self._require_known_parts(node.children[1])
                    self._raise_error(
                        f"Cannot check membership of {left} in {right}", node, TypeMismatchError, code="E0300"
                    )
                # The needle becomes a protocol value, so it must conform like any other conversion.
                self._is_assignable(needle, left, node)
            return BOOL
        if operator in IDENTITY_OPERATORS:
            if not supports_identity(left, right):
                self._raise_error(
                    f"Cannot compare identity of {left} with {right}", node, TypeMismatchError, code="E0300"
                )
            return BOOL
        if isinstance(left, MatrixType) or isinstance(right, MatrixType):
            return self._matrix_operation(operator, left, right, node)  # type: ignore[attr-defined]
        if operator in ORDER_OPERATORS:
            message = f"Cannot compare {left} with {right}"
            if left != right:
                self._raise_error(message, node, TypeMismatchError, code="E0300")
            self._require_order(left, node, message)
            return BOOL
        if operator in {"+", "-", "*", "/"} and (
            left == COMPLEX and right in numeric or right == COMPLEX and left in numeric
        ):
            return COMPLEX
        if (
            operator in {"+", "-", "*", "/", "//", "%", "**", "&", "|", "^", "<<", ">>"}
            and left in integers
            and right in integers
            and (left == BYTE or right == BYTE)
        ):
            promoted = promote_numeric(left, right)
            if promoted in {BYTE, INT8}:
                promoted = INT32
            if operator == "/":
                if promoted in {BYTE, INT8, INT32}:
                    return FLOAT32
                if promoted == INT64:
                    return FLOAT64
            return promoted
        if operator == "**" and (left == COMPLEX or right == COMPLEX):
            self._raise_error(
                "Cannot perform operation '**' with complex operands", node, TypeMismatchError, code="E0300"
            )
        if left != right or left not in numeric:
            self._raise_error(
                f"Cannot perform operation '{operator}' between {left} and {right}",
                node,
                TypeMismatchError,
                code="E0300",
                **self._arithmetic_advice(operator, left),
            )
        if operator in {"&", "|", "^", "<<", ">>", "~"} and left not in integers:
            self._raise_error(f"Operator '{operator}' requires integer operands", node, TypeMismatchError, code="E0300")
        if operator in {"//", "%"} and left == COMPLEX:
            self._raise_error(
                f"Operator '{operator}' does not support complex operands", node, TypeMismatchError, code="E0300"
            )
        if operator == "/":
            if left in {BYTE, INT8, INT32}:
                # A quotient of integer literals takes the declared floating type, as its literals cannot.
                return node.metadata.get("declared_literal_type", FLOAT32)
            if left == INT64:
                return FLOAT64
        return left

    def _visit_LogicalExpression(self, node: ASTNode) -> ASTNode:
        return self._visit_BinaryExpression(node)


__all__ = ["CallableAnalyzerMixin", "ExpressionAnalyzerMixin"]
