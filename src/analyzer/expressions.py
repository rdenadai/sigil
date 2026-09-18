"""Semantic visitors for expressions and operators."""

from __future__ import annotations

import ast
from copy import deepcopy

from src.analyzer.base import LITERAL_TYPES, AnalyzerBase
from src.analyzer.callables import CallableAnalyzerMixin
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ModuleSymbol, ProtocolSymbol, RecordSymbol, VariableSymbol
from src.analyzer.types import (
    BOOL,
    ArrayType,
    BYTE,
    CALLABLE,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    UNKNOWN,
    CollectionType,
    ClassType,
    FunctionType,
    GenericType,
    AssociatedType,
    MapType,
    OptionType,
    PrimitiveType,
    ProtocolType,
    RecordType,
    ResultType,
    SemanticType,
    TypeParameterType,
    UnknownType,
    can_assign,
    common_type,
    promote_numeric,
)
from src.lexer.token import TokenAnnotationTypes, TokenKeyword, TokenOperator
from src.parser.schema import ASTNode, ASTType

NUMERIC_TYPES = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}


class ExpressionAnalyzerMixin(CallableAnalyzerMixin, AnalyzerBase):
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
        self._record_type(node, self._node_type(value))
        return node

    def _visit_literal(self, node: ASTNode) -> ASTNode:
        if node.type == ASTType.BYTE_LITERAL:
            try:
                decoded = ast.literal_eval(f"b'{node.value}'")
            except (SyntaxError, ValueError):
                decoded = None
            if not isinstance(decoded, bytes) or len(decoded) != 1:
                self._raise_error("byte literal must decode to exactly one byte", node)
        return self._record_type(node, LITERAL_TYPES[node.type]) and node

    _visit_BooleanLiteral = _visit_literal
    _visit_ByteLiteral = _visit_literal
    _visit_IntegerLiteral = _visit_literal
    _visit_FloatLiteral = _visit_literal
    _visit_ComplexLiteral = _visit_literal
    _visit_StringLiteral = _visit_literal
    _visit_NoneLiteral = _visit_literal
    _visit_EllipsisLiteral = _visit_literal
    _visit_ObjectLiteral = _visit_literal
    _visit_CallableLiteral = _visit_literal

    def _visit_Identifier(self, node: ASTNode) -> ASTNode:
        symbol = self.current_scope.lookup(node.value)
        if symbol is None:
            self._raise_error(f"Undefined variable '{node.value}'", node)
        if isinstance(symbol, FunctionSymbol):
            if isinstance(symbol.declaration, ASTNode):
                if symbol.declaration.metadata.get("local_function"):
                    node.metadata["local_function"] = True
                node.metadata["function_declaration_id"] = id(symbol.declaration)
            if symbol.type_parameters:
                type_arguments = node.metadata.get("type_arguments", ())
                if not type_arguments:
                    self._raise_error(f"Generic function '{node.value}' requires explicit specialization", node)
                if len(type_arguments) != len(symbol.type_parameters):
                    self._raise_error(
                        f"Function '{node.value}' expects {len(symbol.type_parameters)} type argument(s), "
                        f"got {len(type_arguments)}",
                        node,
                    )
                self._push_type_parameters(symbol.type_parameters)
                try:
                    bindings = {
                        name: self._type_from_ast(type_node)
                        for name, type_node in zip(symbol.type_parameters, type_arguments, strict=True)
                    }
                finally:
                    self._pop_type_parameters()
                self._validate_type_parameter_bounds(symbol, bindings, node)
                signature = self._substitute_type(symbol.type, bindings)
                node.metadata["resolved_type_arguments"] = tuple(bindings[name] for name in symbol.type_parameters)
                node.metadata["specialized_signature"] = signature
                self._record_type(node, signature)
                return node
            if node.metadata.get("type_arguments"):
                self._raise_error(f"Function '{node.value}' is not generic", node)
            self._record_type(node, symbol.type)
            return node
        self._record_type(node, symbol.type)
        return node

    def _visit_UnaryExpression(self, node: ASTNode) -> ASTNode:
        operand = self._safe_visit(node.children[0])
        operand_type = self._node_type(operand) if isinstance(operand, ASTNode) else UNKNOWN
        if isinstance(operand_type, UnknownType):
            return self._record_type(node, operand_type) and node
        if node.value in {TokenOperator.INCREMENT, TokenOperator.DECREMENT}:
            target = node.children[0]
            if target.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                self._raise_error("Postfix increment requires mutable assignable target", node, TypeMismatchError)
            symbol = self.current_scope.lookup(str(target.value))
            if isinstance(symbol, VariableSymbol) and not symbol.is_mutable:
                self._raise_error("Postfix increment requires mutable target", node, TypeMismatchError)
            if operand_type not in NUMERIC_TYPES:
                self._raise_error("Postfix increment requires numeric target", node, TypeMismatchError)
            result_type = operand_type
        elif node.value == TokenKeyword.NOT:
            if operand_type != BOOL:
                self._raise_error("Unary 'not' requires bool", node, TypeMismatchError)
            result_type = BOOL
        elif node.value == TokenOperator.TILDE:
            if operand_type not in {INT8, INT32, INT64}:
                self._raise_error("Unary '~' requires integer operand", node, TypeMismatchError)
            result_type = operand_type
        elif operand_type not in NUMERIC_TYPES:
            self._raise_error(f"Unary operator requires numeric operand, got {operand_type}", node, TypeMismatchError)
        else:
            result_type = operand_type
        return self._record_type(node, result_type) and node

    def _visit_BinaryExpression(self, node: ASTNode) -> ASTNode:
        left = self._safe_visit(node.children[0])
        right = self._safe_visit(node.children[1])
        left_type = self._node_type(left) if isinstance(left, ASTNode) else UNKNOWN
        right_type = self._node_type(right) if isinstance(right, ASTNode) else UNKNOWN
        if isinstance(left_type, UnknownType) or isinstance(right_type, UnknownType):
            return self._record_type(node, UnknownType("binary operand")) and node

        operator = node.value
        operator_name = operator.value if isinstance(operator, TokenOperator) else str(operator)
        operator_name = operator_name.lower()
        if (
            operator_name in {"/", "//", "%"}
            and right.type in {ASTType.INTEGER_LITERAL, ASTType.FLOAT_LITERAL}
            and float(str(right.value).replace("_", "")) == 0
        ):
            self._raise_error("Division by zero", node, TypeMismatchError)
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

    def _binary_result(self, operator: str, left: SemanticType, right: SemanticType, node: ASTNode) -> SemanticType:
        integers = {BYTE, INT8, INT32, INT64}
        numeric = integers | {FLOAT32, FLOAT64, COMPLEX}
        if operator in {"and", "or"}:
            if left != BOOL or right != BOOL:
                self._raise_error(f"Logical operator '{operator}' requires bool operands", node, TypeMismatchError)
            return BOOL
        if operator in {"==", "!="}:
            if left != right and not (left == COMPLEX and right in numeric or right == COMPLEX and left in numeric):
                self._raise_error(f"Cannot compare {left} with {right}", node, TypeMismatchError)
            return BOOL
        if operator == "in":
            if not self._is_membership(left, right):
                self._raise_error(f"Cannot check membership of {left} in {right}", node, TypeMismatchError)
            return BOOL
        if operator in {"is", "is not"}:
            return BOOL
        if operator in {"<", "<=", ">", ">="}:
            if left != right or left not in integers | {FLOAT32, FLOAT64}:
                self._raise_error(f"Cannot compare {left} with {right}", node, TypeMismatchError)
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
            self._raise_error("Cannot perform operation '**' with complex operands", node, TypeMismatchError)
        if left != right or left not in numeric:
            self._raise_error(
                f"Cannot perform operation '{operator}' between {left} and {right}", node, TypeMismatchError
            )
        if operator in {"&", "|", "^", "<<", ">>", "~"} and left not in integers:
            self._raise_error(f"Operator '{operator}' requires integer operands", node, TypeMismatchError)
        if operator in {"//", "%"} and left == COMPLEX:
            self._raise_error(f"Operator '{operator}' does not support complex operands", node, TypeMismatchError)
        if operator == "/":
            if left in {BYTE, INT8, INT32}:
                return FLOAT32
            if left == INT64:
                return FLOAT64
        return left

    def _is_membership(self, item: SemanticType, container: SemanticType) -> bool:
        from src.analyzer.types import ArrayType, CollectionType, MapType, RangeType

        if container == STRING:
            return item == STRING
        if isinstance(container, (CollectionType, ArrayType)):
            return can_assign(container.element, item)
        if isinstance(container, MapType):
            return can_assign(container.key, item) or can_assign(container.value, item)
        if isinstance(container, RangeType):
            return can_assign(container.element, item)
        return False

    def _visit_LogicalExpression(self, node: ASTNode) -> ASTNode:
        return self._visit_BinaryExpression(node)

    def _visit_TernaryExpression(self, node: ASTNode) -> ASTNode:
        condition = self._safe_visit(node.children[0])
        if not isinstance(self._node_type(condition), UnknownType) and self._node_type(condition) != BOOL:
            self._raise_error("Ternary condition requires bool", node, TypeMismatchError)
        true_value = self._safe_visit(node.children[1])
        false_value = self._safe_visit(node.children[2])
        result_type = common_type(self._node_type(true_value), self._node_type(false_value))
        return self._record_type(node, result_type) and node

    def _visit_AssignmentExpression(self, node: ASTNode) -> ASTNode:
        """Analyze an assignment and validate its target and value types."""
        left = node.children[0]
        right = self._safe_visit(node.children[1])
        right_type = self._node_type(right)
        if isinstance(right_type, UnknownType):
            return self._record_type(node, right_type) and node
        if left.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            self._raise_error("Invalid assignment target", left)
        if left.type == ASTType.CLASS_MEMBER_ACCESS:
            assignment_operator = node.token.value if node.token is not None else "="
            previous_target = self._checking_assignment_target
            self._checking_assignment_target = True
            self._safe_visit(left)
            self._checking_assignment_target = previous_target
            receiver = self.current_scope.lookup(str(left.value))
            receiver_type = receiver.type if receiver is not None else None
            if isinstance(receiver, VariableSymbol) and isinstance(receiver_type, (RecordType, GenericType)):
                record_type = receiver_type.base if isinstance(receiver_type, GenericType) else receiver_type
                record = self.current_scope.lookup(record_type.name)
                if isinstance(record, RecordSymbol) and left.children:
                    field_name = str(left.children[0].value)
                    if field_name not in record.fields:
                        self._raise_error(f"Unknown record field '{field_name}'", left)
                    self._raise_error(f"Cannot assign to immutable record field '{field_name}'", left)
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
                    self._raise_error(f"Cannot assign through constant variable '{left.value}'", left)
                protocol_type = receiver_type.base if isinstance(receiver_type, GenericType) else receiver_type
                protocol = self.current_scope.lookup(protocol_type.name)
                attribute = (
                    protocol.attributes.get(str(left.children[0].value))
                    if isinstance(protocol, ProtocolSymbol)
                    else None
                )
                if attribute is None:
                    self._raise_error(f"Unknown protocol field '{left.children[0].value}'", left)
                if not attribute.is_mutable:
                    self._raise_error(f"Cannot assign to constant protocol field '{left.children[0].value}'", left)
                bindings = (
                    dict(zip(protocol.type_parameters, receiver_type.arguments, strict=True))
                    if isinstance(receiver_type, GenericType)
                    else {}
                )
                if isinstance(receiver_type, GenericType):
                    bindings.update(dict(receiver_type.associated_bindings))
                attribute_type = self._substitute_type(attribute.type, bindings)
                if assignment_operator not in {"=", ":="}:
                    if assignment_operator == "**=":
                        self._raise_error("Compound operator '**=' is not supported", node)
                    self._binary_result(assignment_operator[:-1], attribute_type, right_type, node)
                    right_type = attribute_type
                if not self._is_assignable(attribute_type, right_type, node):
                    self._raise_error(
                        f"Cannot assign {self._node_type(right)} to {attribute_type}", node, TypeMismatchError
                    )
                self._record_type(node, attribute_type)
                return node
            class_symbol = receiver if isinstance(receiver, ClassSymbol) else None
            if receiver is not None:
                receiver_type = receiver.type
                class_name = receiver_type.base.name if isinstance(receiver_type, GenericType) else receiver_type.name
                class_symbol = self.current_scope.lookup(class_name)
            if isinstance(class_symbol, ClassSymbol) and left.children:
                attribute = self._find_attribute(class_symbol, str(left.children[0].value))
                if attribute is not None:
                    attribute_type = self._substitute_type(
                        attribute.type,
                        self._class_type_bindings(receiver.type, class_symbol) if receiver is not None else {},
                    )
                    field_name = str(left.children[0].value)
                    assigned_fields = self._constructor_assigned_fields
                    if not attribute.is_mutable:
                        self._raise_error(f"Cannot assign to constant member '{left.children[0].value}'", left)
                    if assignment_operator == "=" and (assigned_fields is None or field_name in assigned_fields):
                        self._raise_error("Cannot initialize an initialized member with '='", node)
                    if (
                        assignment_operator == ":="
                        and assigned_fields is not None
                        and field_name not in assigned_fields
                    ):
                        self._raise_error("Cannot reassign an uninitialized member with ':='", node)
                    if (
                        assignment_operator not in {"=", ":="}
                        and assigned_fields is not None
                        and field_name not in assigned_fields
                    ):
                        self._raise_error(f"Cannot apply '{assignment_operator}' to an uninitialized member", node)
                    assigned_type = right_type
                    if assignment_operator not in {"=", ":="}:
                        if assignment_operator == "**=":
                            self._raise_error("Compound operator '**=' is not supported", node)
                        payload_type = (
                            attribute_type.inner if isinstance(attribute_type, OptionType) else attribute_type
                        )
                        self._binary_result(assignment_operator[:-1], payload_type, right_type, node)
                        assigned_type = attribute_type
                    if not can_assign(attribute_type, assigned_type):
                        self._raise_error(f"Cannot assign {right_type} to {attribute_type}", node, TypeMismatchError)
                    if self._constructor_initialized_fields is not None and str(left.value) == "self":
                        self._constructor_initialized_fields.add(field_name)
                        if self._constructor_assigned_fields is not None:
                            self._constructor_assigned_fields.add(field_name)
                        if self._constructor_explicit_fields is not None:
                            self._constructor_explicit_fields.add(field_name)
            self._record_type(node, attribute_type if attribute is not None else right_type)
            return node
        symbol = self.current_scope.lookup(left.value)
        if symbol is None:
            self._raise_error(f"Undefined variable '{left.value}'", left)
        if isinstance(symbol, VariableSymbol) and not symbol.is_mutable:
            self._raise_error(f"Cannot assign to constant variable '{left.value}'", left)
        assignment_operator = node.token.value if node.token is not None else "="
        if assignment_operator == "=" and symbol.is_initialized:
            self._raise_error("Cannot initialize an initialized variable with '='", node)
        if assignment_operator == ":=" and not symbol.is_initialized:
            self._raise_error("Cannot reassign an uninitialized variable with ':='", node)
        right_type = self._node_type(right)
        if (
            isinstance(symbol, VariableSymbol)
            and isinstance(symbol.type, OptionType)
            and isinstance(symbol.type.inner, UnknownType)
        ):
            symbol.type = OptionType(right_type)
            for node_id, semantic_type in self.node_types.items():
                if isinstance(semantic_type, OptionType) and isinstance(semantic_type.inner, UnknownType):
                    self.node_types[node_id] = symbol.type
        self._record_type(left, symbol.type)
        assigned_type = right_type
        assignment_operator = node.token.value if node.token is not None else "="
        if assignment_operator not in {"=", ":="}:
            if assignment_operator == "**=":
                self._raise_error("Compound operator '**=' is not supported", node)
            payload_type = symbol.type.inner if isinstance(symbol.type, OptionType) else symbol.type
            self._binary_result(assignment_operator[:-1], payload_type, right_type, node)
            assigned_type = symbol.type
        constant_narrowing = False
        if symbol.type in {INT8, INT32, INT64} and right_type in {INT8, INT32, INT64}:
            number = self._constant_integer(right)
            constant_narrowing = number is not None
            if constant_narrowing:
                self._validate_literal_range(symbol.type, right, node)
        if not self._is_assignable(symbol.type, assigned_type, node) and not constant_narrowing:
            self._raise_error(f"Cannot assign {right_type} to {symbol.type}", node, TypeMismatchError)
        if isinstance(symbol, VariableSymbol):
            symbol.is_initialized = True
            symbol.compile_time_integer = self._constant_integer(right) if assignment_operator in {"=", ":="} else None
        self._record_type(node, symbol.type)
        return node

    def _visit_RecordLiteral(self, node: ASTNode) -> ASTNode:
        record = self.current_scope.lookup(str(node.value))
        if not isinstance(record, RecordSymbol):
            self._raise_error(f"Unknown record '{node.value}'", node)
        explicit_nodes = node.metadata.get("type_arguments", ())
        if explicit_nodes and len(explicit_nodes) != len(record.type_parameters):
            self._raise_error(
                f"Record '{node.value}' expects {len(record.type_parameters)} type argument(s), got {len(explicit_nodes)}",
                node,
            )
        bindings = (
            {
                name: self._type_from_ast(type_node)
                for name, type_node in zip(record.type_parameters, explicit_nodes, strict=True)
            }
            if explicit_nodes
            else {}
        )
        seen: set[str] = set()
        supplied = {str(field.value): field for field in node.children}
        for field_node in node.children:
            name = str(field_node.value)
            if name in seen:
                self._raise_error(f"Duplicate field '{name}'", field_node)
            seen.add(name)
            field = record.fields.get(name)
            if field is None:
                self._raise_error(f"Unknown field '{name}'", field_node)
            value = self._safe_visit(field_node.children[0])
            self._infer_type_arguments(field.type, self._node_type(value), bindings, field_node)
        for name, field in record.fields.items():
            if name not in supplied and not field.is_initialized:
                self._raise_error(f"Missing required field '{name}'", node)
        for name in record.type_parameters:
            if name not in bindings or isinstance(bindings[name], (TypeParameterType, UnknownType)):
                self._raise_error(f"Could not infer type parameter '{name}'", node)
        self._validate_type_parameter_bounds(record, bindings, node)
        resolved = tuple(bindings[name] for name in record.type_parameters)
        result = GenericType(record.type, resolved) if resolved else record.type
        for field_node in node.children:
            field = record.fields[str(field_node.value)]
            expected = self._substitute_type(field.type, bindings)
            actual = self._node_type(field_node.children[0])
            if not self._is_assignable(expected, actual, field_node):
                self._raise_error(f"Cannot assign {actual} to {expected}", field_node, TypeMismatchError)
        node.metadata["resolved_type_arguments"] = resolved
        self._record_type(node, result)
        return node

    def _visit_CastExpression(self, node: ASTNode) -> ASTNode:
        from src.analyzer.types import can_cast

        for child in node.children:
            self._safe_visit(child)
        operands = [self._node_type(child) for child in node.children]
        target = self._annotation_type(node.value)
        for source in operands:
            if target == COMPLEX and source == COMPLEX:
                self._raise_error("Cannot use complex as a complex component", node, TypeMismatchError)
            if not can_cast(source, target):
                self._raise_error(f"Cannot cast {source} to {target}", node, TypeMismatchError)
        self._record_type(node, target)
        return node

    def _visit_TryExpression(self, node: ASTNode) -> ASTNode:
        value = self._safe_visit(node.children[0])
        value_type = self._node_type(value)
        if isinstance(value_type, ResultType):
            if not self._function_return_types or not isinstance(self._function_return_types[-1], ResultType):
                self._raise_error(
                    "try expression requires enclosing function to return Result", node, TypeMismatchError
                )
            expected = self._function_return_types[-1]
            if not can_assign(expected.error, value_type.error):
                self._raise_error(
                    "try expression error type is incompatible with enclosing Result", node, TypeMismatchError
                )
            return self._record_type(node, value_type.success) and node
        self._raise_error("try expression requires Result value", node, TypeMismatchError)

    def _visit_StringTemplate(self, node: ASTNode) -> ASTNode:
        for child in node.children:
            self._safe_visit(child)
        self._record_type(node, STRING)
        return node

    def _visit_LambdaExpression(self, node: ASTNode) -> ASTNode:
        """Analyze a lambda expression in its parameter scope."""
        declaration = node.value
        descendants = list(node.children)
        for child in descendants:
            descendants.extend(child.children)
        if self._class_stack and any(
            self._resolves_to_receiver(child.value)
            for child in descendants
            if child.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
        ):
            self._raise_error("Lambdas cannot capture self because this creates an uncollectable cycle", node)
        expected = self._expected_expression_type
        expected_parameters = expected.parameters if isinstance(expected, FunctionType) else ()
        parameters = tuple(
            self._type_from_ast(param.declared_type)
            if param.declared_type is not None
            else (
                expected_parameters[index]
                if index < len(expected_parameters)
                else self._annotation_type(param.value, param.type_name)
            )
            for index, param in enumerate(declaration.params)
        )
        if declaration.return_type_node is not None:
            return_type = self._type_from_ast(declaration.return_type_node)
        elif (
            isinstance(expected, FunctionType)
            and declaration.return_type_name is None
            and declaration.return_type in {None, TokenAnnotationTypes.NONE}
        ):
            return_type = expected.returns
        else:
            return_type = self._annotation_type(declaration.return_type, declaration.return_type_name)
        previous_scope = self.current_scope
        previous_loop_depth = self._loop_depth
        self._enter_scope()
        for param, parameter_type in zip(declaration.params, parameters, strict=True):
            self.current_scope.define(
                param.name, VariableSymbol(param.name, parameter_type, is_mutable=True, is_initialized=True)
            )
        self._function_return_types.append(return_type)
        self._loop_depth = 0
        for child in node.children:
            self._safe_visit(child)
        self._function_return_types.pop()
        self._loop_depth = previous_loop_depth
        self._leave_scope(previous_scope)
        self._record_type(
            node,
            FunctionType(
                "<lambda>",
                parameters,
                return_type,
                tuple(param.name for param in declaration.params),
                tuple(param.default for param in declaration.params),
            ),
        )
        return node

    def _visit_CallExpression_legacy(self, node: ASTNode) -> ASTNode:
        """Analyze a call expression and bind its arguments."""
        if node.value == "super":
            if not self._class_stack or len(self._class_stack[-1].mro) < 2:
                self._raise_error("super is only valid in a derived constructor", node)
            if not self._function_return_types or self._current_function_name != "new":
                self._raise_error("super is only valid in a constructor", node)
            parent = self.current_scope.lookup(self._class_stack[-1].mro[1])
            constructor = parent.methods.get("new") if isinstance(parent, ClassSymbol) else None
            if constructor is None and len(self._class_stack[-1].bases) == 1:
                self._raise_error("Parent class has no constructor", node)
            if len(self._class_stack[-1].bases) > 1:
                self._check_super_pool(node)
            elif constructor is not None:
                signature = self._substitute_type(
                    constructor.type, self._base_type_bindings(self._class_stack[-1], self._class_stack[-1].bases[0])
                )
                self._check_call(node, signature, bound=False)
            self._record_type(node, NONE)
            return node
        symbol = self.current_scope.lookup(str(node.value))
        if isinstance(symbol, ClassSymbol):
            if symbol.is_abstract:
                self._raise_error(f"Cannot construct abstract class '{symbol.name}'", node)
            constructor = symbol.methods.get("new")
            if constructor is not None:
                signature = self._specialize_class_call(node, constructor.type, symbol)
                self._bind_call_arguments(node, signature, bound=True)
            elif node.children:
                self._raise_error(f"Constructor '{node.value}' expects 0 arguments, got {len(node.children)}", node)
            elif any(
                field.value is None and not isinstance(field.type, OptionType) for field in symbol.attributes.values()
            ):
                self._raise_error(f"Class '{node.value}' has required fields but no constructor", node)
            elif symbol.type_parameters:
                signature = self._specialize_class_call(node, FunctionType("new"), symbol)
                self._bind_call_arguments(node, signature, bound=True)
            arguments = tuple(node.metadata.get("resolved_type_arguments", ()))
            self._record_type(node, GenericType(symbol.type, arguments) if arguments else symbol.type)
            return node
        if symbol is None or not isinstance(symbol, (FunctionSymbol, VariableSymbol)):
            self._raise_error(f"Unknown callable '{node.value}'", node)
        signature = symbol.type if isinstance(symbol.type, FunctionType) else symbol.signature
        if not isinstance(signature, FunctionType):
            self._raise_error(f"'{node.value}' is not callable", node)
        arguments = self._visit_call_arguments(node, signature)
        if node.value in {"Ok", "Err"} and len(arguments) != 1:
            self._raise_error(f"{node.value} expects one argument", node)
        if signature.parameters != (CALLABLE,):
            signature = self._specialize_call(node, signature, symbol)
        if node.value not in {"print", "min", "max", "abs", "len", "range"} and signature.parameters != (CALLABLE,):
            self._bind_call_arguments(node, signature)
        if node.value in {"print", "min", "max", "abs", "len", "range"}:
            expected = {"print": 1, "min": 2, "max": 2, "abs": 1, "len": 1, "range": -1}[node.value]
            if expected != -1 and len(arguments) != expected:
                self._raise_error(f"{node.value} expects {expected} argument(s), got {len(arguments)}", node)
            if node.value == "range" and len(arguments) not in {1, 2, 3}:
                self._raise_error(f"range expects 1, 2, or 3 arguments, got {len(arguments)}", node)
            self._validate_builtin_arguments(node, arguments)
        if node.value == "Ok" and arguments:
            result_type = ResultType(self._node_type(arguments[0]), UnknownType("unknown Result error"))
        elif node.value == "Err" and arguments:
            result_type = ResultType(UnknownType("unknown Result value"), self._node_type(arguments[0]))
        elif node.value in {"abs", "min", "max"} and arguments:
            first_type = self._node_type(arguments[0])
            result_type = first_type
        elif node.value == "len":
            result_type = INT32
        elif node.value == "range" and arguments:
            from src.analyzer.types import RangeType

            element = self._node_type(arguments[0])
            result_type = RangeType(element)
        else:
            result_type = signature.returns
        self._record_type(node, result_type)
        return node

    def _validate_builtin_arguments(self, node: ASTNode, arguments: tuple[ASTNode, ...]) -> None:
        name = str(node.value)
        types = [self._node_type(argument) for argument in arguments]

        if name == "print":
            return
        if name == "len":
            if types and not isinstance(types[0], (ArrayType, CollectionType, MapType)) and types[0] != STRING:
                self._raise_error(f"len does not support argument type {types[0]}", node)
            return
        if name == "range":
            for argument, argument_type in zip(arguments, types):
                if argument_type != INT32:
                    self._raise_error(f"range expects int32 arguments, got {argument_type}", argument)
            if len(arguments) == 3 and arguments[2].type == ASTType.INTEGER_LITERAL and int(arguments[2].value) == 0:
                self._raise_error("range step cannot be zero", arguments[2])
            return
        if name == "abs":
            if types and types[0] not in NUMERIC_TYPES - {COMPLEX}:
                self._raise_error(f"abs expects a numeric argument, got {types[0]}", node)
            return
        if name in {"min", "max"} and types:
            if any(value not in NUMERIC_TYPES - {COMPLEX} for value in types):
                self._raise_error(f"{name} expects numeric arguments", node)
            if len(types) == 2 and types[0] != types[1]:
                self._raise_error(f"{name} expects arguments with the same type", node)

    def _check_super_pool(self, node: ASTNode) -> None:
        """Validate named values against every constructor in the concrete MRO."""
        current = self._class_stack[-1]
        if any(argument.type != ASTType.NAMED_ARGUMENT for argument in node.children):
            self._raise_error("Multiple-inheritance super requires named arguments", node)
        names: dict[str, SemanticType] = {}
        required: set[str] = set()
        for base_name in current.mro[1:]:
            base = self.current_scope.lookup(base_name)
            constructor = base.methods.get("new") if isinstance(base, ClassSymbol) else None
            if constructor is None:
                continue
            declaration = constructor.declaration.value.fn
            parameters = (
                declaration.params[1:]
                if declaration.params and declaration.params[0].name == "self"
                else declaration.params
            )
            expected_types = (
                constructor.type.parameters[1:] if parameters is not declaration.params else constructor.type.parameters
            )
            expected_types = tuple(
                self._substitute_type(expected, self._base_type_bindings(current, base_name))
                for expected in expected_types
            )
            for parameter, expected in zip(parameters, expected_types, strict=True):
                if parameter.name in names:
                    self._raise_error(f"Constructor parameter '{parameter.name}' collides in MRO", node)
                names[parameter.name] = expected
                if parameter.default is None:
                    required.add(parameter.name)
        bound: list[ASTNode] = []
        seen: set[str] = set()
        for argument in node.children:
            name = str(argument.value)
            if name not in names:
                self._raise_error(f"Unknown super argument '{name}'", argument)
            if name in seen:
                self._raise_error(f"Argument '{name}' was provided more than once", argument)
            seen.add(name)
            value = self._safe_visit(argument.children[0])
            if not can_assign(names[name], self._node_type(value)):
                self._raise_error(f"Super argument '{name}' type mismatch", value, TypeMismatchError)
            bound.append(value)
        missing = [name for name in required if name not in seen]
        if missing:
            self._raise_error(f"Missing required super argument '{missing[0]}'", node)
        node.metadata["bound_arguments"] = bound
        node.metadata["bound_argument_names"] = tuple(argument.value for argument in node.children)
        node.metadata["bound_argument_types"] = tuple(names[name] for name in node.metadata["bound_argument_names"])

    def _resolves_to_receiver(self, name: object) -> bool:
        """Check whether a referenced local is an alias of the current receiver."""
        seen: set[str] = set()
        current = str(name)
        while current not in seen:
            if current == "self":
                return True
            seen.add(current)
            symbol = self.current_scope.lookup(current)
            if not isinstance(symbol, VariableSymbol) or not isinstance(symbol.value, str):
                return False
            current = symbol.value
        return False

    def _visit_PipeExpression(self, node: ASTNode) -> ASTNode:
        left = self._safe_visit(node.children[0])
        rhs = node.children[1]
        from src.analyzer.types import CollectionType

        left_type = self._node_type(left)
        if isinstance(left_type, CollectionType) and rhs.type == ASTType.IDENTIFIER and rhs.value == "collect":
            lowered = ASTNode(type=ASTType.CALL_EXPRESSION, value="collect", children=[left], token=node.token)
            self._record_type(lowered, left_type)
            self._record_type(node, left_type)
            return lowered
        if isinstance(left_type, CollectionType) and rhs.type in {ASTType.IDENTIFIER, ASTType.CALL_EXPRESSION}:
            function = self.current_scope.lookup(str(rhs.value))
            if isinstance(function, FunctionSymbol) and isinstance(function.type, FunctionType):
                arguments = rhs.children if rhs.type == ASTType.CALL_EXPRESSION else []
                expected = function.type.parameters
                if len(expected) != len(arguments) + 1:
                    self._raise_error(f"Pipe function '{rhs.value}' expects an item plus arguments", rhs)
                if not can_assign(expected[0], left_type.element):
                    self._raise_error(
                        f"Pipe item expects {expected[0]}, got {left_type.element}", rhs, TypeMismatchError
                    )
                for argument, parameter in zip(arguments, expected[1:], strict=True):
                    value = self._safe_visit(argument)
                    if not can_assign(parameter, self._node_type(value)):
                        self._raise_error("Pipe argument type mismatch", argument, TypeMismatchError)
                lowered = ASTNode(type=ASTType.CALL_EXPRESSION, value="map", children=[left, rhs], token=node.token)
                self._record_type(lowered, CollectionType(left_type.name.split("[", 1)[0], function.type.returns))
                self._record_type(node, self._node_type(lowered))
                return lowered
        if rhs.type == ASTType.IDENTIFIER:
            lowered = ASTNode(type=ASTType.CALL_EXPRESSION, value=rhs.value, children=[left], token=node.token)
            return self._visit_CallExpression(lowered)
        if rhs.type == ASTType.CALL_EXPRESSION:
            lowered = ASTNode(
                type=ASTType.CALL_EXPRESSION,
                value=rhs.value,
                children=[left, *rhs.children],
                token=node.token,
            )
            return self._visit_CallExpression(lowered)
        lowered_rhs = self._replace_placeholder(rhs, left)
        result = self._safe_visit(lowered_rhs)
        self._record_type(node, self._node_type(result))
        return result

    def _replace_placeholder(self, node: ASTNode, value: ASTNode) -> ASTNode:
        if node.type == ASTType.IDENTIFIER and node.value == "_":
            return deepcopy(value)
        clone = deepcopy(node)
        clone.children = [self._replace_placeholder(child, value) for child in node.children]
        return clone

    def _visit_ClassMemberAccess(self, node: ASTNode) -> ASTNode:
        """Analyze member access, calls, and super dispatch."""
        if node.value == "super" and self._class_stack:
            current = self._class_stack[-1]
            base_name = current.mro[1] if len(current.mro) > 1 else (current.bases[0] if current.bases else None)
            base = self.current_scope.lookup(base_name) if base_name else None
            member = node.children[0] if node.children else None
            if not isinstance(base, ClassSymbol) or member is None:
                self._raise_error("super is only valid inside a derived class", node)
            method = self._find_method(base, str(member.value))
            if method is None or member.type != ASTType.CALL_EXPRESSION:
                self._raise_error(f"Unknown super member '{member.value}'", member)
            self._check_call(member, method.type, bound=not method.is_static)
            self._record_type(member, method.type.returns)
            self._record_type(node, method.type.returns)
            return node
        receiver = None if "receiver_type" in node.metadata else self.current_scope.lookup(str(node.value))
        if receiver is None and "receiver_type" not in node.metadata and node.value == "self" and self._class_stack:
            receiver = self._class_stack[-1]
        if receiver is None and "receiver_type" not in node.metadata:
            self._raise_error(f"Undefined variable '{node.value}'", node)
        if isinstance(receiver, ModuleSymbol):
            if not node.children:
                self._record_type(node, receiver.type)
                return node
            member = node.children[0]
            member_name = str(member.value)
            symbol = receiver.members.get(member_name)
            if symbol is None:
                self._raise_error(f"Unknown member '{member_name}' on module '{receiver.name}'", member)
            if isinstance(member, ASTNode) and member.type == ASTType.CALL_EXPRESSION:
                if isinstance(symbol, FunctionSymbol) and symbol.is_builtin:
                    for argument in member.children:
                        self._safe_visit(argument.children[0] if argument.type == ASTType.NAMED_ARGUMENT else argument)
                else:
                    self._check_call(member, symbol.type, bound=False)
            self._record_type(node, symbol.type.returns if isinstance(symbol.type, FunctionType) else symbol.type)
            return node
        receiver_type = node.metadata.get("receiver_type")
        if receiver_type is None:
            receiver_type = receiver.type
        from src.analyzer.types import CollectionType

        if isinstance(receiver_type, MapType) and node.children:
            member = node.children[0]
            if member.type != ASTType.CALL_EXPRESSION or str(member.value) not in {"get", "set"}:
                self._raise_error(f"Unknown map member '{member.value}'", member)
            arguments = [self._safe_visit(child) for child in member.children]
            if member.value == "get":
                self._check_call(
                    member,
                    FunctionType(
                        "map.get", (receiver_type.key, receiver_type.value), parameter_names=("key", "default")
                    ),
                    bound=False,
                )
                result_type = receiver_type.value
            else:
                self._check_call(
                    member,
                    FunctionType("map.set", (receiver_type.key, receiver_type.value), parameter_names=("key", "value")),
                    bound=False,
                )
                result_type = NONE
            self._record_type(member, result_type)
            self._record_type(node, result_type)
            return node

        if isinstance(receiver_type, ArrayType) and node.children:
            member = node.children[0]
            if member.type != ASTType.CALL_EXPRESSION or str(member.value) not in {"contains", "get", "set", "len"}:
                self._raise_error(f"Unknown array member '{member.value}'", member)
            arguments = [self._safe_visit(child) for child in member.children]
            if member.value == "contains":
                if not isinstance(receiver_type.element, (PrimitiveType, ClassType)):
                    self._raise_error(
                        f"array.contains does not support element type {receiver_type.element}",
                        member,
                        TypeMismatchError,
                    )
                self._check_call(
                    member,
                    FunctionType("array.contains", (receiver_type.element,), parameter_names=("value",)),
                    bound=False,
                )
                result_type = BOOL
            elif member.value == "get":
                self._check_call(member, FunctionType("array.get", (INT64,), parameter_names=("index",)), bound=False)
                result_type = receiver_type.element
            elif member.value == "set":
                if isinstance(receiver, VariableSymbol) and not receiver.is_mutable:
                    self._raise_error(f"Cannot mutate constant array '{node.value}'", node)
                self._check_call(
                    member,
                    FunctionType("array.set", (INT64, receiver_type.element), parameter_names=("index", "value")),
                    bound=False,
                )
                result_type = NONE
            else:
                if arguments:
                    self._raise_error("array.len expects no arguments", member)
                result_type = INT64
            self._record_type(member, result_type)
            self._record_type(node, result_type)
            return node
        if isinstance(receiver_type, CollectionType) and node.children:
            member = node.children[0]
            if member.type != ASTType.CALL_EXPRESSION or str(member.value) not in {"append", "get", "len"}:
                self._raise_error(f"Unknown collection member '{member.value}'", member)
            arguments = [self._safe_visit(child) for child in member.children]
            if member.value == "append":
                self._check_call(
                    member,
                    FunctionType("list.append", (receiver_type.element,), parameter_names=("value",)),
                    bound=False,
                )
                result_type = NONE
            elif member.value == "get":
                self._check_call(
                    member,
                    FunctionType("list.get", (INT64,), parameter_names=("index",)),
                    bound=False,
                )
                result_type = receiver_type.element
            else:
                if arguments:
                    self._raise_error("collection.len expects no arguments", member)
                result_type = INT64
            self._record_type(member, result_type)
            self._record_type(node, result_type)
            return node
        if (
            isinstance(receiver_type, (ProtocolType, GenericType))
            and (isinstance(receiver_type, ProtocolType) or isinstance(receiver_type.base, ProtocolType))
            and node.children
        ):
            protocol_type = receiver_type if isinstance(receiver_type, ProtocolType) else receiver_type.base
            protocol = self.current_scope.lookup(protocol_type.name)
            if not isinstance(protocol, ProtocolSymbol):
                self._raise_error(f"Type '{receiver_type}' has no members", node)
            member = node.children[0]
            member_name = str(member.value)
            if member.type == ASTType.CALL_EXPRESSION:
                method = protocol.methods.get(member_name)
                if method is None:
                    self._raise_error(f"Unknown member '{member_name}' on '{protocol.name}'", member)
                signature_bindings = {"Self": receiver_type}
                if isinstance(receiver_type, GenericType) and isinstance(receiver_type.base, ProtocolType):
                    signature_bindings.update(zip(protocol_type.type_parameters, receiver_type.arguments, strict=True))
                    signature_bindings.update(dict(receiver_type.associated_bindings))
                bound_type = self._type_parameter_bound_type(receiver_type.name)
                if isinstance(bound_type, GenericType) and isinstance(bound_type.base, ProtocolType):
                    signature_bindings.update(zip(bound_type.base.type_parameters, bound_type.arguments, strict=True))
                    signature_bindings.update(dict(bound_type.associated_bindings))
                signature = self._substitute_type(method.type, signature_bindings)
                unbound = self._unbound_associated_type(signature.returns)
                if unbound is not None:
                    self._raise_error(
                        f"Protocol '{protocol.name}' requires an associated type binding for '{unbound.name}'",
                        member,
                    )
                self._check_call(member, signature, bound=True)
                self._record_type(member, signature.returns)
                self._record_type(node, signature.returns)
                return node
            attribute = protocol.attributes.get(member_name)
            if attribute is None:
                self._raise_error(f"Unknown member '{member_name}' on '{protocol.name}'", member)
            attribute_type = self._substitute_type(
                attribute.type,
                {
                    "Self": receiver_type,
                    **(
                        dict(zip(protocol_type.type_parameters, receiver_type.arguments, strict=True))
                        if isinstance(receiver_type, GenericType)
                        else {}
                    ),
                    **(dict(receiver_type.associated_bindings) if isinstance(receiver_type, GenericType) else {}),
                },
            )
            unbound = self._unbound_associated_type(attribute_type)
            if unbound is not None:
                self._raise_error(
                    f"Protocol '{protocol.name}' requires an associated type binding for '{unbound.name}'",
                    member,
                )
            if member.children:
                member.metadata["receiver_type"] = attribute_type
                self._safe_visit(member)
                attribute_type = self._node_type(member)
            self._record_type(member, attribute_type)
            self._record_type(node, attribute_type)
            return node
        if isinstance(receiver_type, TypeParameterType):
            protocol = self._type_parameter_bound(receiver_type.name)
            if protocol is None:
                self._raise_error(f"Type '{receiver_type}' has no members", node)
            if not node.children:
                self._record_type(node, receiver_type)
                return node
            member = node.children[0]
            member_name = str(member.value)
            if member.type == ASTType.CALL_EXPRESSION:
                method = protocol.methods.get(member_name)
                if method is None:
                    self._raise_error(f"Unknown member '{member_name}' on '{protocol.name}'", member)
                signature_bindings = {"Self": receiver_type}
                bound_type = self._type_parameter_bound_type(receiver_type.name)
                if isinstance(bound_type, GenericType) and isinstance(bound_type.base, ProtocolType):
                    signature_bindings.update(zip(bound_type.base.type_parameters, bound_type.arguments, strict=True))
                    signature_bindings.update(dict(bound_type.associated_bindings))
                signature = self._substitute_type(method.type, signature_bindings)
                self._check_call(member, signature, bound=True)
                self._record_type(member, signature.returns)
                self._record_type(node, signature.returns)
                return node
            attribute = protocol.attributes.get(member_name)
            if attribute is None:
                self._raise_error(f"Unknown member '{member_name}' on '{protocol.name}'", member)
            signature_bindings = {"Self": receiver_type}
            bound_type = self._type_parameter_bound_type(receiver_type.name)
            if isinstance(bound_type, GenericType) and isinstance(bound_type.base, ProtocolType):
                signature_bindings.update(zip(bound_type.base.type_parameters, bound_type.arguments, strict=True))
                signature_bindings.update(dict(bound_type.associated_bindings))
            attribute_type = self._substitute_type(attribute.type, signature_bindings)
            if member.children:
                member.metadata["receiver_type"] = attribute_type
                self._safe_visit(member)
                attribute_type = self._node_type(member)
            self._record_type(member, attribute_type)
            self._record_type(node, attribute_type)
            return node
        record_type = receiver_type.base if isinstance(receiver_type, GenericType) else receiver_type
        if isinstance(record_type, RecordType):
            record = self.current_scope.lookup(record_type.name)
            if not isinstance(record, RecordSymbol):
                self._raise_error(f"Type '{receiver_type}' has no members", node)
            member = node.children[0]
            attribute = record.fields.get(str(member.value))
            if attribute is None:
                self._raise_error(f"Unknown member '{member.value}' on '{record.name}'", member)
            bindings = (
                dict(zip(record.type_parameters, receiver_type.arguments, strict=True))
                if isinstance(receiver_type, GenericType)
                else {}
            )
            attribute_type = self._substitute_type(attribute.type, bindings)
            if member.children:
                member.metadata["receiver_type"] = attribute_type
                self._safe_visit(member)
                attribute_type = self._node_type(member)
            self._record_type(member, attribute_type)
            self._record_type(node, attribute_type)
            return node
        class_name = receiver_type.base.name if isinstance(receiver_type, GenericType) else receiver_type.name
        class_symbol = self.current_scope.lookup(class_name) if hasattr(receiver_type, "name") else None
        if not isinstance(class_symbol, ClassSymbol):
            self._raise_error(f"Type '{receiver_type}' has no members", node)
        if not node.children:
            self._record_type(node, receiver_type)
            return node
        member = node.children[0]
        member_name = str(member.value)
        if isinstance(member, ASTNode) and member.type == ASTType.CALL_EXPRESSION:
            if member_name == "new" and not isinstance(receiver, ClassSymbol):
                self._raise_error("Constructor 'new' must be called on its class", member)
            if member_name == "new" and class_symbol.is_abstract:
                self._raise_error(f"Cannot construct abstract class '{class_symbol.name}'", member)
            method = self._find_method(class_symbol, member_name)
            if method is None:
                self._raise_error(f"Unknown member '{member_name}' on '{class_symbol.name}'", member)
            if method.is_static and not isinstance(receiver, ClassSymbol):
                self._raise_error(f"Static method '{member_name}' must be called on its class", member)
            bindings = self._class_type_bindings(receiver_type, class_symbol)
            method_signature = self._method_signature(class_symbol, receiver_type, member_name, method.type, bindings)
            member.metadata["resolved_method_owner"] = self._method_owner(class_symbol, member_name)
            member.metadata["receiver_class"] = class_name
            if method.type_parameters:
                for argument in member.children:
                    self._safe_visit(argument.children[0] if argument.type == ASTType.NAMED_ARGUMENT else argument)
                method_signature = self._specialize_call(member, method_signature, method)
                root = self._virtual_method_root(class_symbol, member_name)
                member.metadata["virtual_slot_root"] = root
            self._check_call(member, method_signature, bound=not method.is_static)
            self._record_type(member, method_signature.returns)
            self._record_type(node, method_signature.returns)
            return node
        attribute = self._find_attribute(class_symbol, member_name)
        if attribute is None:
            self._raise_error(f"Unknown member '{member_name}' on '{class_symbol.name}'", member)
        if (
            self._constructor_initialized_fields is not None
            and not self._checking_assignment_target
            and node.value == "self"
            and member_name not in self._constructor_initialized_fields
        ):
            self._raise_error(f"Field '{member_name}' read before constructor initialization", member)
        attribute_type = self._member_type(class_symbol, receiver_type, member_name)
        if member.children:
            member.metadata["receiver_type"] = attribute_type
            self._safe_visit(member)
            attribute_type = self._node_type(member)
        self._record_type(member, attribute_type)
        self._record_type(node, attribute_type)
        return node

    def _class_type_bindings(self, receiver_type: SemanticType, class_symbol: ClassSymbol) -> dict[str, SemanticType]:
        if not isinstance(receiver_type, GenericType):
            return {}
        return dict(zip(class_symbol.type_parameters, receiver_type.arguments, strict=True))

    def _method_owner(self, class_symbol: ClassSymbol, name: str) -> str | None:
        for owner in class_symbol.mro or (class_symbol.name,):
            symbol = self.current_scope.lookup(owner)
            if isinstance(symbol, ClassSymbol) and name in symbol.methods:
                return owner
        return None

    def _virtual_method_root(self, class_symbol: ClassSymbol, name: str) -> str:
        """Return the oldest declaration that owns a virtual method slot."""
        for owner in reversed(class_symbol.mro or (class_symbol.name,)):
            symbol = self.current_scope.lookup(owner)
            if isinstance(symbol, ClassSymbol) and name in symbol.methods:
                return owner
        return class_symbol.name

    def _member_type(self, class_symbol: ClassSymbol, receiver_type: SemanticType, name: str) -> SemanticType:
        """Resolve member type through one or more parameterized base classes."""
        bindings = self._class_type_bindings(receiver_type, class_symbol)
        attribute = class_symbol.attributes.get(name)
        if attribute is not None:
            return self._substitute_type(attribute.type, bindings)
        for index, base_name in enumerate(class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases):
            base = self.current_scope.lookup(base_name)
            if not isinstance(base, ClassSymbol):
                continue
            base_bindings = dict(bindings)
            if index < len(class_symbol.base_types):
                base_type = self._substitute_type(class_symbol.base_types[index], bindings)
                if isinstance(base_type, GenericType):
                    base_bindings.update(dict(zip(base.type_parameters, base_type.arguments, strict=True)))
            attribute = self._find_attribute(base, name)
            if attribute is not None:
                return self._substitute_type(attribute.type, base_bindings)
        return UnknownType(f"unknown member: {name}")

    def _find_method(self, class_symbol: ClassSymbol, name: str) -> FunctionSymbol | None:
        """Find a method through a class's MRO."""
        method = class_symbol.methods.get(name)
        if method is not None:
            return method
        for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
            base = self.current_scope.lookup(base_name)
            if isinstance(base, ClassSymbol):
                method = base.methods.get(name)
                if method is not None:
                    return method
        return None

    def _find_attribute(self, class_symbol: ClassSymbol, name: str) -> VariableSymbol | None:
        """Find an attribute through a class's MRO."""
        attribute = class_symbol.attributes.get(name)
        if attribute is not None:
            return attribute
        for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
            base = self.current_scope.lookup(base_name)
            if isinstance(base, ClassSymbol):
                attribute = base.attributes.get(name)
                if attribute is not None:
                    return attribute
        return None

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

    def _bind_call_arguments(
        self,
        node: ASTNode,
        signature: FunctionType,
        *,
        bound: bool = False,
        require_named: bool = False,
    ) -> list[ASTNode]:
        """Bind positional and named arguments to a signature."""
        has_receiver = bound and signature.parameter_names and signature.parameter_names[0] == "self"
        parameters = signature.parameters[1:] if has_receiver and signature.parameters else signature.parameters
        names = signature.parameter_names[1:] if has_receiver else signature.parameter_names
        defaults = signature.defaults[1:] if has_receiver else signature.defaults
        if len(names) != len(parameters):
            names = tuple(str(index) for index in range(len(parameters)))
        parameter_indices = {name: index for index, name in enumerate(names)}
        arguments = []
        position = 0
        for child in node.children:
            value = child.children[0] if child.type == ASTType.NAMED_ARGUMENT else child
            index = parameter_indices.get(str(child.value)) if child.type == ASTType.NAMED_ARGUMENT else position
            if child.type != ASTType.NAMED_ARGUMENT:
                position += 1
            previous = self._expected_expression_type
            self._expected_expression_type = (
                parameters[index] if index is not None and index < len(parameters) else None
            )
            try:
                arguments.append(
                    child
                    if value.type == ASTType.CALL_EXPRESSION and "resolved_type_arguments" in value.metadata
                    else self._safe_visit(child)
                )
            finally:
                self._expected_expression_type = previous
        bound_arguments: list[ASTNode | None] = [None] * len(parameters)
        supplied = [False] * len(parameters)
        source_indices: list[int] = []
        if (
            all(argument.type != ASTType.NAMED_ARGUMENT for argument in arguments)
            and not any(default is not None for default in defaults)
            and len(arguments) != len(parameters)
        ):
            self._raise_error(f"Function expects {len(parameters)} arguments, got {len(arguments)}", node)
        next_position = 0
        named_seen = False
        for argument in arguments:
            if argument.type == ASTType.NAMED_ARGUMENT:
                named_seen = True
                name = str(argument.value)
                index = parameter_indices.get(name)
                if index is None:
                    self._raise_error(f"Unknown argument '{name}'", argument)
                if bound_arguments[index] is not None:
                    self._raise_error(f"Argument '{name}' was provided more than once", argument)
                bound_arguments[index] = argument.children[0]
                supplied[index] = True
                source_indices.append(index)
            else:
                if named_seen:
                    self._raise_error("Positional argument cannot follow named argument", argument)
                if next_position >= len(parameters):
                    self._raise_error(f"Function expects at most {len(parameters)} arguments", node)
                bound_arguments[next_position] = argument
                supplied[next_position] = True
                source_indices.append(next_position)
                next_position += 1
        for index, expected in enumerate(parameters):
            if bound_arguments[index] is None:
                default = defaults[index] if index < len(defaults) else None
                if default is None:
                    self._raise_error(f"Missing required argument '{names[index]}'", node)
                bound_arguments[index] = default
            argument = bound_arguments[index]
            if not self._is_assignable(expected, self._node_type(argument), argument):
                self._raise_error(
                    f"Argument {index + 1} expects {expected}, got {self._node_type(argument)}",
                    argument,
                    TypeMismatchError,
                )
        if require_named and any(argument.type != ASTType.NAMED_ARGUMENT for argument in arguments):
            self._raise_error("Multiple-inheritance super requires named arguments", node)
        node.metadata["bound_arguments"] = bound_arguments
        node.metadata["bound_argument_defaults"] = [not value for value in supplied]
        node.metadata["bound_argument_names"] = names
        node.metadata["bound_argument_types"] = parameters
        node.metadata["bound_argument_source_indices"] = source_indices
        return [argument for argument in bound_arguments if argument is not None]


__all__ = ["CallableAnalyzerMixin", "ExpressionAnalyzerMixin"]
