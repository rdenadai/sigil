"""Semantic visitors for expressions and operators."""

from __future__ import annotations

import ast
from copy import deepcopy
from typing import NoReturn

from src.analyzer.base import LITERAL_TYPES, AnalyzerBase
from src.analyzer.comptime import UNKNOWN_INTEGER, merged_integer
from src.analyzer.conversions import COLLECTION_LITERALS, is_floating, stores_elements, stores_key
from src.analyzer.expressions.comparisons import (
    is_protocol_value,
    IDENTITY_OPERATORS,
    MEMBERSHIP_OPERATORS,
    comparison_union,
    membership_targets,
    protocol_membership_element,
    supports_identity,
)
from src.analyzer.expressions.literal_operands import LiteralOperandAnalyzerMixin, literal_chain
from src.analyzer.expressions.numeric_literals import NumericLiteralAnalyzerMixin
from src.analyzer.float_range import fits_float, float_value
from src.lexer.scanners import decode_char_literal, decode_string_value
from src.analyzer.expressions.field_targets import FieldTargetAnalyzerMixin
from src.analyzer.expressions.members import MemberExpressionAnalyzerMixin
from src.analyzer.expressions.pipes import keep_call, outer_pipes
from src.analyzer.expressions.templates import StringTemplateAnalyzerMixin
from src.analyzer.expressions.arithmetic import ArithmeticAnalyzerMixin
from src.analyzer.expressions.cloning import CloneAnalyzerMixin
from src.analyzer.expressions.static_values import StaticValueAnalyzerMixin
from src.analyzer.expressions.equality import EqualityAnalyzerMixin
from src.analyzer.expressions.iteration import IterationAnalyzerMixin
from src.analyzer.expressions.ordering import ORDER_OPERATORS, OrderAnalyzerMixin
from src.analyzer.expressions.text import TextAnalyzerMixin
from src.analyzer.callables import CallableAnalyzerMixin
from src.analyzer.matrix.methods import MATRIX_LENGTH_HELP
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.unary_ternary import UnaryTernaryAnalyzerMixin, signed_integer_literal
from src.analyzer.place_help import place_help
from src.analyzer.type_system.rows import is_row_type
from src.analyzer.symbols import (
    ClassSymbol,
    FunctionSymbol,
    ProtocolSymbol,
    EnumSymbol,
    RecordSymbol,
    RefinementSymbol,
    VariableSymbol,
)
from src.analyzer.open_types import close_type, is_open
from src.analyzer.types import (
    BOOL,
    ArrayType,
    BYTE,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    TO_BASE,
    UNKNOWN,
    CollectionType,
    FunctionType,
    EnumType,
    GenericType,
    AssociatedType,
    ClassType,
    JunctionType,
    MapType,
    MatrixType,
    OptionType,
    ProtocolType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    UnknownType,
    can_assign,
    substitute_type,
    is_printable,
    promote_numeric,
)
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType

NUMERIC_TYPES = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}


def _is_unicode_scalar(value: int) -> bool:
    return 0 <= value <= 0x10FFFF and not 0xD800 <= value <= 0xDFFF


class ExpressionAnalyzerMixin(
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

    def _visit_NamedArgument(self, node: ASTNode) -> ASTNode:
        """Analyze and record the type of a named argument."""
        value = self._safe_visit(node.children[0])
        self._record_type(node, self._value_type(value))
        return node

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
            except (SyntaxError, UnicodeError, ValueError):
                self._raise_error("string literal must contain valid UTF-8 text", node, code="E0380")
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
            self._raise_error(f"Undefined variable '{node.value}'", node, code="E0361")
        node.metadata["resolved_symbol"] = symbol
        if isinstance(symbol, FunctionSymbol):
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
            (kind for operand, kind in operands if literal_chain(operand) is None),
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
            self._check_handle_comparison(operator, left, right, node)  # type: ignore[attr-defined]
            if (
                left != right
                and not (left == COMPLEX and right in numeric or right == COMPLEX and left in numeric)
                and comparison_union(left, right) is None
            ):
                self._raise_error(f"Cannot compare {left} with {right}", node, TypeMismatchError, code="E0300")
            if (union := comparison_union(left, right)) is not None:
                for operand in node.children:
                    self._widen_literals(operand, union)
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

    def _assigned_attribute_type(self, target: ASTNode) -> SemanticType | None:
        """Return the declared type of an assigned class field, when the target is one."""
        if target.type != ASTType.CLASS_MEMBER_ACCESS or not target.children:
            return None
        receiver = self._field_receiver(target)
        if not isinstance(receiver, VariableSymbol):
            return None
        kind = receiver.type
        base = kind.base if isinstance(kind, GenericType) else kind
        if not isinstance(base, ClassType):
            return None
        owner = self.current_scope.lookup(base.name) or self._lookup_symbol_by_codegen_name(base.name)
        if not isinstance(owner, ClassSymbol):
            return None
        name = str(target.children[0].value)
        return self._member_type(owner, kind, name) if self._find_attribute(owner, name) is not None else None

    def _visit_AssignmentExpression(self, node: ASTNode) -> ASTNode:
        """Analyze an assignment and validate its target and value types."""
        left = node.children[0]
        target = self.current_scope.lookup(left.value) if left.type == ASTType.IDENTIFIER else None
        kind = target.type if isinstance(target, VariableSymbol) else self._assigned_attribute_type(left)
        if node.token is not None and node.token.value not in {"=", ":="}:
            previous_expected = self._expected_expression_type
            self._declare_wide_literal(node.children[1], kind, operand=True)  # type: ignore[call-arg]
            self._expected_expression_type = kind
            try:
                right = self._safe_visit(node.children[1])
            finally:
                self._expected_expression_type = previous_expected
        elif isinstance(target, VariableSymbol):
            right = self._visit_expecting(node.children[1], kind)
        else:
            right = self._visit_declared(node.children[1], kind)
        right_type = self._node_type(right)
        if isinstance(right_type, UnknownType):
            return self._record_type(node, right_type) and node
        if left.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            self._raise_error("Invalid assignment target", left, code="E0365")
        if left.type == ASTType.CLASS_MEMBER_ACCESS:
            assignment_operator = node.token.value if node.token is not None else "="
            previous_target = self._checking_assignment_target
            self._checking_assignment_target = True
            self._safe_visit(left)
            self._checking_assignment_target = previous_target
            if id(left) in self._error_nodes:
                # The target already reported its error; checking it again would repeat it.
                self._record_type(node, self._value_type(left))
                return node
            if left.metadata.get("module_member"):
                symbol = left.metadata.get("resolved_symbol")
                named = left.children[0]
                while named.children:
                    named = named.children[0]
                member_name = str(named.value)
                if not isinstance(symbol, VariableSymbol):
                    self._raise_error(
                        f"Cannot assign to non-variable module member '{member_name}'", left, code="E0365"
                    )
                if not symbol.is_mutable:
                    namespace = self.current_scope.lookup(str(left.value))
                    what = "member" if isinstance(namespace, ClassSymbol) else "module member"
                    self._raise_error(f"Cannot assign to constant {what} '{member_name}'", left, code="E0366")
                symbol.reassigned = True
                self._note_replaced(symbol)
                if assignment_operator == "=" and symbol.is_initialized:
                    self._raise_error("Cannot initialize an initialized variable with '='", node, code="E0367")
                if assignment_operator == ":=" and not symbol.is_initialized:
                    self._raise_error("Cannot reassign an uninitialized variable with ':='", node, code="E0367")
                if assignment_operator in {"=", ":="}:
                    if right.type in COLLECTION_LITERALS:
                        self._contextualize_literal(right, symbol.type)  # type: ignore[attr-defined]
                    right_type = self._placed_type(right, symbol.type)  # type: ignore[attr-defined]
                assigned_type = self._compound_assignment_type(assignment_operator, symbol.type, right_type, node)
                if not self._is_assignable(symbol.type, assigned_type, node):
                    self._raise_error(
                        f"Cannot assign {right_type} to {symbol.type}",
                        node,
                        TypeMismatchError,
                        code="E0300",
                        help=place_help(right, right_type, symbol.type, f"Provide a value of type {symbol.type}"),
                    )
                self._record_type(node, symbol.type)
                self._convert_storage(right, symbol.type)
                return node
            if assignment_operator != "=" and left.children:
                self._replaced_names.add(str(left.children[0].value))
            receiver = self._field_receiver(left)
            receiver_type = receiver.type if receiver is not None else None
            attribute = None
            if isinstance(receiver, VariableSymbol) and isinstance(receiver_type, (RecordType, GenericType)):
                record_type = receiver_type.base if isinstance(receiver_type, GenericType) else receiver_type
                record = self.current_scope.lookup(record_type.name) or self._lookup_symbol_by_codegen_name(
                    record_type.name
                )
                if isinstance(record, RecordSymbol) and left.children:
                    field_name = str(left.children[0].value)
                    if field_name not in record.fields:
                        self._raise_error(
                            f"Unknown record field '{field_name}'",
                            left,
                            code="E0308",
                            note=f"Record '{record.name}' does not declare a field named '{field_name}'",
                            help="Use one of the record's declared fields",
                        )
                    self._raise_error(f"Cannot assign to immutable record field '{field_name}'", left, code="E0366")
            if isinstance(receiver_type, TypeParameterType):
                receiver_type = self._type_parameter_bound_type(receiver_type.name) or receiver_type
            if (
                receiver_type is not None
                and (
                    isinstance(receiver_type, ProtocolType)
                    or isinstance(receiver_type, GenericType)
                    and isinstance(receiver_type.base, ProtocolType)
                )
                and left.children
            ):
                if isinstance(receiver, VariableSymbol) and not receiver.is_mutable:
                    self._raise_error(f"Cannot assign through constant variable '{left.value}'", left, code="E0366")
                protocol_type = receiver_type.base if isinstance(receiver_type, GenericType) else receiver_type
                protocol = self.current_scope.lookup(protocol_type.name) or self._lookup_symbol_by_codegen_name(
                    protocol_type.name
                )
                attribute = (
                    protocol.attributes.get(str(left.children[0].value))
                    if isinstance(protocol, ProtocolSymbol)
                    else None
                )
                if attribute is None:
                    self._raise_error(f"Unknown protocol field '{left.children[0].value}'", left, code="E0362")
                if not attribute.is_mutable:
                    owner = "read-only row" if is_row_type(protocol_type) else "constant protocol"
                    self._raise_error(f"Cannot assign to {owner} field '{left.children[0].value}'", left, code="E0366")
                bindings = (
                    dict(zip(protocol.type_parameters, receiver_type.arguments, strict=True))
                    if isinstance(receiver_type, GenericType)
                    else {}
                )
                if isinstance(receiver_type, GenericType):
                    bindings.update(dict(receiver_type.associated_bindings))
                attribute_type = self._substitute_type(attribute.type, bindings)
                right_type = self._contextualized_assignment(assignment_operator, right, attribute_type)
                assigned_type = self._compound_assignment_type(assignment_operator, attribute_type, right_type, node)
                if not self._is_assignable(attribute_type, assigned_type, node):
                    self._raise_error(
                        f"Cannot assign {self._node_type(right)} to {attribute_type}",
                        node,
                        TypeMismatchError,
                        code="E0300",
                    )
                self._record_type(node, attribute_type)
                self._convert_storage(right, attribute_type)
                return node
            class_symbol = receiver if isinstance(receiver, ClassSymbol) else None
            if receiver is not None:
                receiver_type = receiver.type
                class_name = receiver_type.base.name if isinstance(receiver_type, GenericType) else receiver_type.name
                class_symbol = self.current_scope.lookup(class_name) or self._lookup_symbol_by_codegen_name(class_name)
            if isinstance(class_symbol, ClassSymbol) and left.children:
                attribute = self._find_attribute(class_symbol, str(left.children[0].value))
                if attribute is not None:
                    field_name = str(left.children[0].value)
                    attribute_type = (
                        self._member_type(class_symbol, receiver.type, field_name)
                        if receiver is not None
                        else attribute.type
                    )
                    assigned_fields = self._constructor_assigned_fields if left.value == "self" else None
                    if not attribute.is_mutable:
                        self._raise_error(
                            f"Cannot assign to constant member '{left.children[0].value}'", left, code="E0366"
                        )
                    if assignment_operator == "=" and (assigned_fields is None or field_name in assigned_fields):
                        self._raise_error(
                            "Cannot initialize an initialized member with '='",
                            node,
                            code="E0367",
                            help="Use ':=' to replace the value that the field has from its declaration",
                        )
                    if (
                        assignment_operator == ":="
                        and assigned_fields is not None
                        and field_name not in assigned_fields
                    ):
                        self._raise_error("Cannot reassign an uninitialized member with ':='", node, code="E0367")
                    if (
                        assignment_operator not in {"=", ":="}
                        and assigned_fields is not None
                        and field_name not in assigned_fields
                    ):
                        self._raise_error(
                            f"Cannot apply '{assignment_operator}' to an uninitialized member", node, code="E0367"
                        )
                    right_type = self._contextualized_assignment(assignment_operator, right, attribute_type)
                    assigned_type = self._compound_assignment_type(
                        assignment_operator, attribute_type, right_type, node
                    )
                    if not self._is_assignable(attribute_type, assigned_type, node):
                        self._raise_error(
                            f"Cannot assign {right_type} to {attribute_type}",
                            node,
                            TypeMismatchError,
                            code="E0300",
                        )
                    self._convert_storage(right, attribute_type)
                    if self._constructor_initialized_fields is not None and str(left.value) == "self":
                        self._constructor_initialized_fields.add(field_name)
                        if self._constructor_assigned_fields is not None:
                            self._constructor_assigned_fields.add(field_name)
                        if self._constructor_explicit_fields is not None:
                            self._constructor_explicit_fields.add(field_name)
            if attribute is None:
                self._raise_error("Invalid assignment target", left, code="E0365")
            self._record_type(node, attribute_type)
            return node
        symbol = self.current_scope.lookup(left.value)
        if symbol is None:
            self._raise_error(f"Undefined variable '{left.value}'", left, code="E0361")
        if not isinstance(symbol, VariableSymbol):
            self._raise_error(f"Cannot assign to non-variable '{left.value}'", left, code="E0365")
        left.metadata["resolved_symbol"] = symbol
        if not symbol.is_mutable:
            self._raise_error(f"Cannot assign to constant variable '{left.value}'", left, code="E0366")
        symbol.reassigned = True
        self._note_replaced(symbol)
        self._reject_captured_assignment(str(left.value), left)
        if getattr(symbol, "codegen_name", None) is not None:
            left.metadata["codegen_name"] = symbol.codegen_name
        assignment_operator = node.token.value if node.token is not None else "="
        if assignment_operator == "=" and symbol.is_initialized:
            self._raise_error("Cannot initialize an initialized variable with '='", node, code="E0367")
        if assignment_operator == ":=" and not symbol.is_initialized:
            self._raise_error("Cannot reassign an uninitialized variable with ':='", node, code="E0367")
        self._track_receiver_aliases([(symbol, right)])
        if isinstance(symbol.type, OptionType) and isinstance(symbol.type.inner, UnknownType):
            original_type = symbol.type
            symbol.type = OptionType(right_type)
            self.open_option_declarations.pop(id(symbol), None)
            for node_id in self._option_inference_nodes.pop(id(symbol), ()):
                if self.node_types.get(node_id) is original_type:
                    self.node_types[node_id] = symbol.type
        self._record_type(left, symbol.type)
        if assignment_operator in {"=", ":="}:
            if right.type in COLLECTION_LITERALS:
                self._contextualize_literal(right, symbol.type)  # type: ignore[attr-defined]
            right_type = self._placed_type(right, symbol.type)  # type: ignore[attr-defined]
        assigned_type = self._compound_assignment_type(assignment_operator, symbol.type, right_type, node)
        constant_narrowing = False
        if symbol.type in {INT8, INT32, INT64} and right_type in {INT8, INT32, INT64}:
            number = self._constant_integer(right)
            constant_narrowing = number is not None
            if constant_narrowing:
                self._validate_literal_range(symbol.type, right, node)  # type: ignore[attr-defined]
                if assignment_operator in {"=", ":="}:
                    constant_narrowing = self._fold_integer(right, symbol.type)
        if not self._is_assignable(symbol.type, assigned_type, node) and not constant_narrowing:
            help = place_help(right, right_type, symbol.type, None)
            self._raise_error(
                f"Cannot assign {right_type} to {symbol.type}", node, TypeMismatchError, code="E0300", help=help
            )
        symbol.is_initialized = True
        self._set_compile_time_integer(
            symbol, self._constant_integer(right) if assignment_operator in {"=", ":="} else None
        )
        self._record_type(node, symbol.type)
        self._convert_storage(right, symbol.type)
        return node

    def _contextualized_assignment(self, operator: str, value: ASTNode, target: SemanticType) -> SemanticType:
        """Give a literal assigned to a field the field's numeric type, as an argument gets its parameter's."""
        if operator in {"=", ":="}:
            self._contextualize_literal(value, target)  # type: ignore[attr-defined]
            return self._placed_type(value, target)  # type: ignore[attr-defined]
        return self._node_type(value)

    def _compound_assignment_type(
        self, operator: str, target_type: SemanticType, value_type: SemanticType, node: ASTNode
    ) -> SemanticType:
        if operator in {"=", ":="}:
            return value_type
        payload_type = target_type.inner if isinstance(target_type, OptionType) else target_type
        if isinstance(payload_type, (ClassType, GenericType, RecordType, TypeParameterType)):
            payload_type = target_type  # Only a number in an Option can be computed in place.
        for operand_type in (payload_type, value_type):
            self._require_known(operand_type)
        refined = payload_type.wide
        payload_type = refined or payload_type
        result = self._binary_result(operator[:-1], payload_type, value_type, node)
        if result != payload_type and (result == COMPLEX or isinstance(result, MatrixType)):
            self._raise_error(f"Cannot assign {result} to {target_type}", node, TypeMismatchError, code="E0300")
        return refined or target_type  # The result of an operation has no refinement.

    def _visit_CastExpression(self, node: ASTNode) -> ASTNode:
        from src.analyzer.types import can_cast

        if node.metadata.get("implicit_conversion"):
            self._restore_converted_operand(node)
            return self._safe_visit(node)
        target = self._annotation_type(node.value)
        for child in node.children:
            # Integer arithmetic keeps its own width, and the cast converts its result.
            if child.type != ASTType.BINARY_EXPRESSION or is_floating(child):
                self._declare_wide_literal(child, target, operand=True)  # type: ignore[call-arg]
            self._safe_visit(child)
        operands = [self._node_type(child) for child in node.children]
        if target == STRING and self._visit_text_cast(node):  # type: ignore[attr-defined]
            return node
        for source in operands:
            if target == COMPLEX and source == COMPLEX:
                self._raise_error("Cannot use complex as a complex component", node, TypeMismatchError, code="E0300")
            self._require_known(source)
            if not can_cast(source, target):
                self._raise_error(f"Cannot cast {source} to {target}", node, TypeMismatchError, code="E0300")
        self._record_type(node, target)
        return node

    def _visit_TryExpression(self, node: ASTNode) -> ASTNode:
        if self._in_finally and not self._finally_catch_depth:
            self._raise_error("try in finally requires an exhaustive catch", node, TypeMismatchError, code="E0300")
        previous_expected = self._expected_expression_type
        expected_return = self._function_return_types[-1] if self._function_return_types else None
        declared = node.metadata.get("declared_type")
        if isinstance(expected_return, ResultType) and (place := declared or previous_expected) is not None:
            self._expected_expression_type = (
                place if isinstance(place, ResultType) else ResultType(place, expected_return.error)
            )
            # The value can still become an Option, a member of a union or a wider number. A type parameter stays exact.
            if (
                declared is not None
                and not isinstance(declared, (OptionType, UnionType))
                and self._contains_type_parameter(declared)  # type: ignore[attr-defined]
            ):
                self._declare_wide_literal(node.children[0], self._expected_expression_type)
        try:
            value = self._safe_visit(node.children[0])
        finally:
            self._expected_expression_type = previous_expected
        if (computation := self._computation_here()) is not None:  # type: ignore[attr-defined]
            computation.exit = computation.exit or node
        value_type = self._node_type(value)
        if isinstance(value_type, ResultType):
            failure_frames = getattr(self, "_try_failure_frames", ())
            if failure_frames:
                symbols, failures = failure_frames[-1]
                failures.append([symbol.compile_time_integer for symbol in symbols])
            if not self._function_return_types or not isinstance(self._function_return_types[-1], ResultType):
                self._raise_error(
                    "try expression requires enclosing function to return Result",
                    node,
                    TypeMismatchError,
                    code="E0300",
                )
            expected = self._function_return_types[-1]
            into_protocol = is_protocol_value(expected.error)
            if not (
                self._is_assignable(expected.error, value_type.error, node)  # type: ignore[attr-defined]
                if into_protocol
                else can_assign(expected.error, value_type.error)
            ):
                self._raise_error(
                    "try expression error type is incompatible with enclosing Result",
                    node,
                    TypeMismatchError,
                    code="E0300",
                )
            if not into_protocol:  # The code of `try` makes the protocol value from the error alone.
                self._convert_storage(node.children[0], ResultType(value_type.success, expected.error))
            return self._record_type(node, value_type.success) and node
        self._require_known(value_type)
        self._raise_error("try expression requires Result value", node, TypeMismatchError, code="E0300")

    def _visit_lambda_default(self, param, parameter_type: SemanticType) -> frozenset[str]:
        if param.default is None:
            return frozenset()
        try:
            return self._visit_parameter_default(param, parameter_type)  # type: ignore[attr-defined]
        except SemanticError as error:
            # Report it here, so that the lambda's scope is left and its body is checked.
            self._record_semantic_error(param.default, error)
            return frozenset()

    def _visit_LambdaExpression(self, node: ASTNode) -> ASTNode:
        """Analyze a lambda expression in its parameter scope."""
        declaration = node.value
        self._validate_effect_names(node)
        self._reject_receiver_capture(node)  # type: ignore[attr-defined]
        expected = self._expected_expression_type
        while isinstance(expected, OptionType):
            expected = expected.inner
        expected_parameters = expected.parameters if isinstance(expected, FunctionType) else ()
        for param in declaration.params:
            if not param.has_annotation and not isinstance(expected, FunctionType):
                self._raise_error(
                    f"Cannot infer the type of parameter '{param.name}'",
                    node,
                    code="E0373",
                    help=f"Write it, such as `lambda {param.name}: int32 => ...`",
                )
        parameters = tuple(
            self._type_from_ast(param.declared_type)
            if param.declared_type is not None
            else (
                expected_parameters[index]
                if index < len(expected_parameters) and not param.has_annotation
                else self._validate_named_type(param.type_name, node)
                if param.type_name
                else self._annotation_type(param.value, param.type_name)
            )
            for index, param in enumerate(declaration.params)
        )
        self._reject_static_protocol_types(parameters, node)
        unannotated = (
            declaration.return_type_node is None
            and declaration.return_type_name is None
            and declaration.return_type is None
        )
        # A call has yet to infer this return type, so the body decides it.
        open_return = unannotated and isinstance(expected, FunctionType) and self._is_open(expected.returns)  # type: ignore[attr-defined]
        infers_return = unannotated and (
            not isinstance(expected, FunctionType) or isinstance(expected.returns, UnknownType) or open_return
        )
        if declaration.return_type_node is not None:
            return_type = self._type_from_ast(declaration.return_type_node)
        elif unannotated and isinstance(expected, FunctionType):
            return_type = expected.returns
        elif declaration.return_type_name:
            return_type = self._validate_named_type(declaration.return_type_name, node)
        else:
            return_type = self._annotation_type(declaration.return_type, declaration.return_type_name)
        previous_scope = self.current_scope
        previous_loop_depth = self._loop_depth
        self._enter_scope().is_function = True
        default_effects = []
        for param, parameter_type in zip(declaration.params, parameters, strict=True):
            default_effects.append(self._visit_lambda_default(param, parameter_type))
            self.current_scope.define(
                param.name, VariableSymbol(param.name, parameter_type, is_mutable=True, is_initialized=True)
            )
        self._function_return_types.append(return_type)
        self._loop_depth = 0
        previous_expected = self._expected_expression_type
        previous_effects = self._current_effects
        self._current_effects = self._canonical_effects(declaration.effects)
        previous_clauses = self._effect_clauses
        self._effect_clauses = []
        previous_handlers = self._effect_handlers
        self._effect_handlers = []
        self._inferred_effects.append(set())
        self._expected_expression_type = None if infers_return and not open_return else return_type
        previous_finally = self._in_finally
        self._in_finally = False
        self._async_contexts.append(False)
        if node.children[0].type == ASTType.MATCH_EXPRESSION and not infers_return and return_type != NONE:
            self._declare_wide_literal(node.children[0], return_type)
        try:
            self._safe_visit(node.children[0])
            if infers_return:
                return_type = self._value_type(node.children[0])
            else:
                self._check_lambda_body(node.children[0], return_type)
        finally:
            self._async_contexts.pop()
            self._in_finally = previous_finally
            self._expected_expression_type = previous_expected
            self._current_effects = previous_effects
            self._effect_clauses = previous_clauses
            self._effect_handlers = previous_handlers
            inferred_effects = self._inferred_effects.pop()
            self._function_return_types.pop()
            self._loop_depth = previous_loop_depth
            self._leave_scope(previous_scope)
        if len(node.children) == 1:
            self._convert_storage(node.children[0], return_type, element=True)
        self._record_type(
            node,
            FunctionType(
                "<lambda>",
                parameters,
                return_type,
                tuple(param.name for param in declaration.params),
                tuple(param.default for param in declaration.params),
                self._canonical_effects(declaration.effects) | inferred_effects,
                tuple(default_effects),
                declaration.is_pure,
            ),
        )
        return node

    def _check_lambda_body(self, body: ASTNode, expected: SemanticType) -> None:
        """Hold the body expression to the return type, as a return statement does."""
        if expected == NONE:
            return  # The body runs for its effects and its value is dropped.
        self._contextualize_literal(body, expected)  # type: ignore[attr-defined]
        if body.type == ASTType.TRY_EXPRESSION and isinstance(expected, ResultType):
            expected = expected.success  # A successful `try` is wrapped in Ok again.
        actual = self._placed_type(body, expected)  # type: ignore[attr-defined]
        if not self._is_assignable(expected, actual, body):
            self._raise_error(
                f"Cannot return {actual} from lambda returning {expected}",
                body,
                TypeMismatchError,
                code="E0300",
                help=place_help(body, actual, expected, f"Use a body of type {expected}"),
            )

    def _validate_builtin_arguments(self, node: ASTNode, arguments: tuple[ASTNode, ...]) -> None:
        name = str(node.value)
        types = [self._node_type(argument) for argument in arguments]

        if name == "print":
            argument_type = types[0]
            if self._render_effectful_text(arguments[0], argument_type):  # type: ignore[attr-defined]
                return
            if not isinstance(argument_type, JunctionType) and self._validate_print_argument_type(
                argument_type, arguments[0]
            ):
                self._defer_text(node, argument_type)  # type: ignore[attr-defined]
            return
        if name == "len":
            sized = (ArrayType, CollectionType, MapType, TupleType)
            if (
                types
                and not isinstance(types[0], sized)
                and types[0] != STRING
                and not self._len_method(types[0], node)
            ):
                self._raise_error(
                    f"len does not support argument type {types[0]}",
                    node,
                    code="E0307",
                    help=MATRIX_LENGTH_HELP
                    if types and isinstance(types[0], MatrixType)
                    else "Define a method len(self) -> int64 on the type to give it a length",
                )
            return
        if name == "range":
            for argument, argument_type in zip(arguments, types):
                if argument_type not in {INT32, INT64}:
                    self._raise_error(
                        f"range expects int32 or int64 arguments, got {argument_type}", argument, code="E0307"
                    )
            return
        if name == "abs":
            if types and types[0] not in NUMERIC_TYPES - {COMPLEX}:
                self._raise_error(f"abs expects a numeric argument, got {types[0]}", node, code="E0307")
            return
        if name in {"min", "max"} and types:
            for value in types:
                self._require_order(value, node, f"{name} expects values that have an order, got {value}", "E0307")
            if len(types) == 2 and types[0] != types[1]:
                self._raise_error(f"{name} expects arguments with the same type", node, code="E0307")

    def _validate_print_argument_type(self, argument_type: SemanticType, node: ASTNode) -> bool:
        """Check a print argument, or return True when its type depends on specialization."""
        if isinstance(argument_type, UnknownType) or is_open(argument_type) or is_printable(argument_type):
            return False
        if self._contains_type_parameter(argument_type) or self._unbound_associated_type(argument_type) is not None:
            return True
        if isinstance(argument_type, JunctionType):
            if self._junction_printable(argument_type):  # type: ignore[attr-defined]
                return False
            self._raise_error(
                f"print does not support junction member type in '{argument_type}'",
                node,
                TypeMismatchError,
                code="E0382",
            )
        self._require_text(argument_type, node, f"print does not support argument type '{argument_type}'")  # type: ignore[attr-defined]
        return False

    def _visit_PipeExpression(self, node: ASTNode) -> ASTNode:
        if id(node) in self._analyzed_pipes:
            return node
        # Visiting an expression can return a copy, but code generation emits the node in the tree.
        left, rhs = node.children
        self._safe_visit(left)
        # The lowered stage visits its piped value again, which would double the work at every pipe in it.
        analyzed = {id(pipe) for pipe in outer_pipes(left)} - self._analyzed_pipes
        self._analyzed_pipes |= analyzed
        try:
            return self._visit_pipe_stage(node, left, rhs)
        finally:
            self._analyzed_pipes -= analyzed

    def _visit_pipe_stage(self, node: ASTNode, left: ASTNode, rhs: ASTNode) -> ASTNode:
        """Analyze one stage of a pipe, whose piped value ``left`` is already analyzed."""
        from src.analyzer.types import CollectionType

        left_type = self._node_type(left)
        if "assert_pattern" in rhs.metadata or (
            rhs.type == ASTType.IDENTIFIER
            and rhs.value == "assert_matches"
            and self.current_scope.lookup("assert_matches") is None
        ):
            # Its second argument is a pattern, which a pipe cannot supply.
            self._raise_error("assert_matches cannot be a pipe stage", rhs, code="E0385")
        if isinstance(left_type, CollectionType) and rhs.type == ASTType.IDENTIFIER and rhs.value == "collect":
            self._raise_error(
                "collection pipes must use to_list() instead of collect", rhs, TypeMismatchError, code="E0385"
            )
        # `f[Item](a)` still reads as an indexed call; the call analysis turns it into `f` with a type argument.
        indexed = rhs.metadata.get("junction_callable_receiver_expression")
        if isinstance(left_type, CollectionType) and rhs.type in {ASTType.IDENTIFIER, ASTType.CALL_EXPRESSION}:
            function = self.current_scope.lookup(str(rhs.value if indexed is None else indexed.children[0].value))
            if (
                isinstance(function, FunctionSymbol)
                and not function.is_builtin
                and isinstance(function.type, FunctionType)
            ):
                self._raise_error(
                    "collection pipes must use transform(callback) instead of a bare function",
                    rhs,
                    TypeMismatchError,
                    code="E0385",
                )
        if rhs.type == ASTType.IDENTIFIER:
            lowered = ASTNode(type=ASTType.CALL_EXPRESSION, value=rhs.value, children=[left], token=node.token)
            result = self._visit_CallExpression(lowered)
            keep_call(node, lowered)
            self._record_type(rhs, self._value_type(result))
            self._record_type(node, self._value_type(result))
            return result
        if rhs.type == ASTType.CALL_EXPRESSION:
            lowered = ASTNode(
                type=ASTType.CALL_EXPRESSION,
                value=rhs.value,
                children=[left, *rhs.children],
                token=node.token,
            )
            for key in ("type_arguments", "junction_callable_receiver_expression"):
                if key in rhs.metadata:
                    lowered.metadata[key] = rhs.metadata[key]
            result = self._visit_CallExpression(lowered)
            if lowered.type == ASTType.CALL_EXPRESSION:
                rhs.value = lowered.value
            keep_call(node, lowered)
            self._record_type(rhs, self._value_type(result))
            self._record_type(node, self._value_type(result))
            return result
        if rhs.type == ASTType.CLASS_MEMBER_ACCESS:
            lowered = self._pipe_member_call(rhs, left)
            result = self.visit(lowered)
            # Codegen emits this call: its member chain holds the resolution metadata.
            node.metadata["pipe_member_call"] = lowered
            original, analyzed = rhs, lowered
            while True:
                if (semantic_type := self.node_types.get(id(analyzed))) is not None:
                    self._record_copied_type(original, semantic_type)
                if not original.children or original.type == ASTType.CALL_EXPRESSION:
                    break
                original, analyzed = original.children[0], analyzed.children[0]
            self._record_type(node, self._value_type(result))
            return result
        lowered_rhs = self._replace_placeholder(rhs, left)
        result = self._safe_visit(lowered_rhs)
        if isinstance(result, ASTNode):
            self._copy_pipe_analysis(result, rhs)
        placeholders = {
            self._node_type(part)
            for part in self._run_nodes([rhs])
            if part.type == ASTType.IDENTIFIER and part.value == "_"
        }
        if placeholders == {FLOAT64}:
            # The placeholders are copies of the piped value, so a literal takes the type they found.
            self._widen_literals(left, FLOAT64)
        self._record_type(node, self._value_type(result))
        return result

    def _pipe_member_call(self, member: ASTNode, value: ASTNode) -> ASTNode:
        """Copy a `m.f` or `m.f(a)` stage as the call `m.f(value)` or `m.f(value, a)`."""
        if member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
            inner = self._pipe_member_call(member.children[0], value)
            return ASTNode(member.type, member.value, [inner], member.token, dict(member.metadata))
        arguments = member.children if member.type == ASTType.CALL_EXPRESSION else []
        return ASTNode(ASTType.CALL_EXPRESSION, member.value, [value, *arguments], member.token, dict(member.metadata))

    def _copy_pipe_analysis(self, analyzed: ASTNode, original: ASTNode) -> None:
        if analyzed.metadata.get("implicit_conversion") and not original.metadata.get("implicit_conversion"):
            operand = ASTNode(original.type, original.value, original.children, original.token, original.metadata)
            original.type, original.value, original.children = analyzed.type, None, [operand]
            original.metadata = {"implicit_conversion": True}
        if original.type == ASTType.IDENTIFIER and original.value == "_":
            semantic_type = self.node_types.get(id(analyzed))
            if semantic_type is not None:
                self._record_copied_type(original, semantic_type)
            return
        semantic_type = self.node_types.get(id(analyzed))
        if semantic_type is not None:
            self._record_copied_type(original, semantic_type)
        original.metadata.update(analyzed.metadata)
        for analyzed_child, original_child in zip(analyzed.children, original.children, strict=False):
            if isinstance(analyzed_child, ASTNode) and isinstance(original_child, ASTNode):
                self._copy_pipe_analysis(analyzed_child, original_child)

    def _replace_placeholder(self, node: ASTNode, value: ASTNode) -> ASTNode:
        if node.type == ASTType.IDENTIFIER and node.value == "_":
            # A conversion rewrites its operand in place, so each placeholder needs a node of its own.
            copies = {}
            for pipe in outer_pipes(value):
                piped = ASTNode(pipe.type, pipe.value, pipe.children, pipe.token, dict(pipe.metadata))
                self._record_copied_type(piped, self._node_type(pipe))
                self._analyzed_pipes.add(id(piped))
                copies[id(pipe)] = piped
            return deepcopy(value, copies)
        clone = deepcopy(node)
        clone.children = [self._replace_placeholder(child, value) for child in node.children]
        return clone

    def _check_call(
        self,
        node: ASTNode,
        signature: FunctionType,
        *,
        bound: bool = True,
        require_named: bool = False,
    ) -> None:
        """Validate a call against its function signature."""
        self._bind_call_arguments(node, signature, bound=bound, require_named=require_named)

    def _call_argument_needs_visit(self, node: ASTNode, expected: SemanticType | None) -> bool:
        if node.type == ASTType.JUNCTION_LITERAL or id(node) not in self.node_types:
            return True
        if node.type != ASTType.CALL_EXPRESSION or node.value not in {"Ok", "Err"}:
            return False
        symbol = node.metadata.get("resolved_symbol")
        if not isinstance(symbol, FunctionSymbol) or not symbol.is_builtin:
            return False
        # Result constructors need the expected type of the inactive variant, too.
        result_context = self._nested_result_context(expected)
        return result_context is not None and self._node_type(node) != result_context

    def _bind_call_arguments(
        self,
        node: ASTNode,
        signature: FunctionType,
        *,
        bound: bool = False,
        require_named: bool = False,
    ) -> list[ASTNode]:
        """Bind positional and named arguments to a signature."""
        has_receiver = bool(bound and signature.parameter_names and signature.parameter_names[0] == "self")
        parameters = signature.parameters[1:] if has_receiver and signature.parameters else signature.parameters
        names = signature.parameter_names[1:] if has_receiver else signature.parameter_names
        defaults = signature.defaults[1:] if has_receiver else signature.defaults
        if len(names) != len(parameters):
            names = tuple(str(index) for index in range(len(parameters)))
        parameter_indices = {name: index for index, name in enumerate(names)}
        arguments = []
        position = 0
        for child in node.children:
            if child.type == ASTType.SPREAD_EXPRESSION:
                if not isinstance(self._node_type(child), TupleType):
                    source = child.children[0]
                    previous = self._expected_expression_type
                    spread_expected: SemanticType | None = (
                        TupleType(tuple(parameters[position : position + len(source.children)]))
                        if source.type == ASTType.TUPLE_LITERAL
                        else None
                    )
                    self._expected_expression_type = spread_expected  # type: ignore[assignment]
                    self._declare_wide_literal(child, self._expected_expression_type)
                    try:
                        self._safe_visit(child)
                    finally:
                        self._expected_expression_type = previous
                self._contextualize_spread_literals(child, parameters, position)  # type: ignore[attr-defined]
                arguments.extend(self._call_spread_items(child))  # type: ignore[attr-defined]
                position += len(self._call_spread_items(child))  # type: ignore[attr-defined]
                continue
            value = child.children[0] if child.type == ASTType.NAMED_ARGUMENT else child
            index = parameter_indices.get(str(child.value)) if child.type == ASTType.NAMED_ARGUMENT else position
            if child.type != ASTType.NAMED_ARGUMENT:
                position += 1
            kind = parameters[index] if index is not None and index < len(parameters) else None
            arguments.append(
                self._visit_expecting(child, kind) if self._call_argument_needs_visit(value, kind) else child
            )
            if index is not None and index < len(parameters):
                if value.type in {
                    ASTType.TUPLE_LITERAL,
                    ASTType.LIST_LITERAL,
                    ASTType.SET_LITERAL,
                    ASTType.ARRAY_LITERAL,
                    ASTType.MATRIX_LITERAL,
                    ASTType.MAP_LITERAL,
                }:
                    wrapper = ASTNode(type=ASTType.TUPLE_LITERAL, children=[value], token=value.token)
                    spread = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[wrapper], token=value.token)
                    self._contextualize_spread_literals(spread, (parameters[index],), 0)  # type: ignore[attr-defined]
                else:
                    self._contextualize_integer_literal(value, parameters[index])  # type: ignore[attr-defined]
        if any(child.metadata.get("invalid_spread") for child in node.children):
            # The number of arguments is unknown, and the spread is already reported.
            return arguments
        bound_arguments: list[ASTNode | None] = [None] * len(parameters)
        supplied = [False] * len(parameters)
        source_indices: list[int] = []
        if (
            all(argument.type != ASTType.NAMED_ARGUMENT for argument in arguments)
            and not any(default is not None for default in defaults)
            and len(arguments) != len(parameters)
        ):
            callee = f"'{node.value}'" if isinstance(node.value, str) and node.value else "Function"
            # Names are positions when the signature has none; a position says nothing to the reader.
            missing = ", ".join(f"'{name}'" for name in names[len(arguments) :] if not name.isdigit())
            self._raise_error(
                f"{callee} expects {len(parameters)} arguments, got {len(arguments)}"
                + (f": missing {missing}" if missing else ""),
                node,
                code="E0306",
                help=f"Provide {missing}" if missing else f"Provide {len(parameters)} arguments",
            )
        next_position = 0
        named_seen = False
        for argument in arguments:
            if argument.type == ASTType.NAMED_ARGUMENT:
                named_seen = True
                name = str(argument.value)
                index = parameter_indices.get(name)
                if index is None:
                    self._raise_error(f"Unknown argument '{name}'", argument, code="E0363")
                if bound_arguments[index] is not None:
                    self._raise_error(f"Argument '{name}' was provided more than once", argument, code="E0363")
                bound_arguments[index] = argument.children[0]
                supplied[index] = True
                source_indices.append(index)
            else:
                if named_seen:
                    self._raise_error("Positional argument cannot follow named argument", argument, code="E0363")
                if next_position >= len(parameters):
                    self._raise_error(
                        f"Function expects at most {len(parameters)} arguments",
                        node,
                        code="E0306",
                        help=f"Provide no more than {len(parameters)} arguments",
                    )
                bound_arguments[next_position] = argument
                supplied[next_position] = True
                source_indices.append(next_position)
                next_position += 1
        for index, expected in enumerate(parameters):
            if bound_arguments[index] is None:
                default = defaults[index] if index < len(defaults) else None
                if default is None:
                    self._raise_error(
                        f"Missing required argument '{names[index]}'",
                        node,
                        code="E0306",
                        help=f"Provide argument '{names[index]}'",
                    )
                callable_symbol = node.metadata.get("resolved_symbol")
                if isinstance(callable_symbol, VariableSymbol) and callable_symbol.is_mutable:
                    if index + int(has_receiver) < len(signature.default_effects):
                        self._check_effects(signature.default_effects[index + int(has_receiver)], node, default=True)
                    if id(node) not in self._queued_callable_default_checks:
                        self._queued_callable_default_checks.add(id(node))
                        self._pending_callable_default_checks.append((node, callable_symbol))
                bound_arguments[index] = default
            argument = bound_arguments[index]
            argument_type = self._value_type(argument)  # type: ignore[arg-type]
            if not supplied[index]:
                argument_type = self._substitute_type(
                    argument_type, node.metadata.get("default_type_substitutions", {})
                )
            elif argument is not None:
                self._close_literal(argument, expected)  # type: ignore[attr-defined]
                argument_type = self._placed_type(argument, expected)  # type: ignore[attr-defined]
            if not self._is_assignable(expected, argument_type, argument):
                self._raise_error(
                    f"Argument {index + 1} expects {expected}, got {argument_type}",
                    argument,
                    TypeMismatchError,
                    code="E0307",
                    note=f"Parameter '{names[index]}' is declared as {expected}",
                    help=place_help(argument, argument_type, expected, f"Pass a value of type {expected}"),
                )
            if supplied[index] and argument is not None:
                self._convert_storage(
                    argument,
                    expected,
                    element=stores_elements(signature.name),
                    key=stores_key(signature.name, index),
                )
        if require_named and any(argument.type != ASTType.NAMED_ARGUMENT for argument in arguments):
            self._raise_error("Multiple-inheritance super requires named arguments", node, code="E0363")
        node.metadata["bound_arguments"] = bound_arguments
        node.metadata["bound_argument_defaults"] = [not value for value in supplied]
        for index, omitted in enumerate(node.metadata["bound_argument_defaults"]):
            if omitted and index + int(has_receiver) < len(signature.default_effects):
                self._check_effects(signature.default_effects[index + int(has_receiver)], node, default=True)
        node.metadata["bound_argument_names"] = names
        node.metadata["bound_argument_types"] = parameters
        node.metadata["bound_argument_source_indices"] = source_indices
        return [argument for argument in bound_arguments if argument is not None]


__all__ = ["CallableAnalyzerMixin", "ExpressionAnalyzerMixin"]
