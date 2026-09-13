"""Semantic visitors for expressions and operators."""

from __future__ import annotations

from copy import deepcopy
from src.analyzer.base import AnalyzerBase, LITERAL_TYPES
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ModuleSymbol, VariableSymbol
from src.analyzer.types import (
    BOOL,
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
    SemanticType,
    UNKNOWN,
    UnknownType,
    FunctionType,
    MapType,
    ResultType,
    OptionType,
    can_assign,
    common_type,
)
from src.analyzer.schema import TypeMismatchError
from src.lexer.token import TokenKeyword, TokenOperator
from src.parser.schema import ASTNode, ASTType


NUMERIC_TYPES = {INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}


class ExpressionAnalyzerMixin(AnalyzerBase):
    """Expression visitors mixed into ``SemanticAnalyzer``."""

    def _visit_literal(self, node: ASTNode) -> ASTNode:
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
        if operator_name in {"/", "//", "%"} and right.type in {ASTType.INTEGER_LITERAL, ASTType.FLOAT_LITERAL}:
            if float(str(right.value).replace("_", "")) == 0:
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
        integers = {INT8, INT32, INT64}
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
        if operator in {"+", "-", "*", "/", "**"} and (
            left == COMPLEX and right in numeric or right == COMPLEX and left in numeric
        ):
            return COMPLEX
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
        from src.analyzer.types import CollectionType, MapType, RangeType

        if container == STRING:
            return item == STRING
        if isinstance(container, CollectionType):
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
        left = node.children[0]
        right = self._safe_visit(node.children[1])
        if left.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            self._raise_error("Invalid assignment target", left)
        if left.type == ASTType.CLASS_MEMBER_ACCESS:
            self._safe_visit(left)
            right_type = self._node_type(right)
            receiver = self.current_scope.lookup(str(left.value))
            class_symbol = receiver if isinstance(receiver, ClassSymbol) else None
            if receiver is not None:
                class_symbol = self.current_scope.lookup(receiver.type.name)
            if isinstance(class_symbol, ClassSymbol) and left.children:
                attribute = self._find_attribute(class_symbol, str(left.children[0].value))
                if attribute is not None:
                    if not attribute.is_mutable:
                        self._raise_error(f"Cannot assign to constant member '{left.children[0].value}'", left)
                    if not can_assign(attribute.type, right_type):
                        self._raise_error(f"Cannot assign {right_type} to {attribute.type}", node, TypeMismatchError)
            self._record_type(node, right_type)
            return node
        symbol = self.current_scope.lookup(left.value)
        if symbol is None:
            self._raise_error(f"Undefined variable '{left.value}'", left)
        if isinstance(symbol, VariableSymbol) and not symbol.is_mutable:
            self._raise_error(f"Cannot assign to constant variable '{left.value}'", left)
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
        if assignment_operator != "=":
            assigned_type = self._binary_result(assignment_operator[:-1], symbol.type, right_type, node)
        if not can_assign(symbol.type, assigned_type):
            self._raise_error(f"Cannot assign {right_type} to {symbol.type}", node, TypeMismatchError)
        if isinstance(symbol, VariableSymbol):
            symbol.is_initialized = True
        self._record_type(node, right_type)
        return node

    def _visit_CastExpression(self, node: ASTNode) -> ASTNode:
        from src.analyzer.types import can_cast

        operand = self._safe_visit(node.children[0])
        target = self._annotation_type(node.value)
        source = self._node_type(operand)
        if not can_cast(source, target):
            self._raise_error(f"Cannot cast {source} to {target}", node, TypeMismatchError)
        self._record_type(node, target)
        return node

    def _visit_TryExpression(self, node: ASTNode) -> ASTNode:
        value = self._safe_visit(node.children[0])
        value_type = self._node_type(value)
        from src.analyzer.types import ResultType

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
        declaration = node.value
        parameters = tuple(
            self._type_from_ast(param.declared_type)
            if param.declared_type is not None
            else self._annotation_type(param.value, param.type_name)
            for param in declaration.params
        )
        return_type = self._annotation_type(declaration.return_type, declaration.return_type_name)
        previous_scope = self.current_scope
        self._enter_scope()
        for param, parameter_type in zip(declaration.params, parameters, strict=True):
            self.current_scope.define(
                param.name, VariableSymbol(param.name, parameter_type, is_mutable=True, is_initialized=True)
            )
        self._function_return_types.append(return_type)
        for child in node.children:
            self._safe_visit(child)
        self._function_return_types.pop()
        self._leave_scope(previous_scope)
        self._record_type(node, FunctionType("<lambda>", parameters, return_type))
        return node

    def _visit_CallExpression(self, node: ASTNode) -> ASTNode:
        symbol = self.current_scope.lookup(str(node.value))
        if isinstance(symbol, ClassSymbol):
            arguments = [self._safe_visit(child) for child in node.children]
            constructor = symbol.methods.get("new")
            parameters = (
                constructor.type.parameters
                if constructor is not None and isinstance(constructor.type, FunctionType)
                else ()
            )
            if len(arguments) != len(parameters):
                self._raise_error(
                    f"Constructor '{node.value}' expects {len(parameters)} arguments, got {len(arguments)}", node
                )
            for index, (argument, expected) in enumerate(zip(arguments, parameters, strict=False)):
                actual = self._node_type(argument)
                if not can_assign(expected, actual):
                    self._raise_error(
                        f"Constructor argument {index + 1} of '{node.value}' expects {expected}, got {actual}",
                        argument,
                        TypeMismatchError,
                    )
            self._record_type(node, symbol.type)
            return node
        if symbol is None or not isinstance(symbol, (FunctionSymbol, VariableSymbol)):
            self._raise_error(f"Unknown callable '{node.value}'", node)
        signature = symbol.type if isinstance(symbol.type, FunctionType) else symbol.signature
        if not isinstance(signature, FunctionType):
            self._raise_error(f"'{node.value}' is not callable", node)
        arguments = [self._safe_visit(child) for child in node.children]
        if node.value in {"Ok", "Err"} and len(arguments) != 1:
            self._raise_error(f"{node.value} expects one argument", node)
        if len(arguments) != len(signature.parameters) and signature.parameters != (CALLABLE,):
            self._raise_error(
                f"Function '{node.value}' expects {len(signature.parameters)} arguments, got {len(arguments)}",
                node,
            )
        if signature.parameters != (CALLABLE,):
            for index, (argument, expected) in enumerate(zip(arguments, signature.parameters, strict=False)):
                actual = self._node_type(argument)
                if not can_assign(expected, actual):
                    self._raise_error(
                        f"Argument {index + 1} of '{node.value}' expects {expected}, got {actual}",
                        argument,
                        TypeMismatchError,
                    )
        if node.value == "Ok" and arguments:
            result_type = ResultType(self._node_type(arguments[0]), UnknownType("unknown Result error"))
        elif node.value == "Err" and arguments:
            result_type = ResultType(UnknownType("unknown Result value"), self._node_type(arguments[0]))
        else:
            result_type = signature.returns
        self._record_type(node, result_type)
        return node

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
        receiver = self.current_scope.lookup(str(node.value))
        if receiver is None and node.value == "self" and self._class_stack:
            receiver = self._class_stack[-1]
        if receiver is None:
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
                self._check_call(member, symbol.type, bound=False)
            self._record_type(node, symbol.type.returns if isinstance(symbol.type, FunctionType) else symbol.type)
            return node
        receiver_type = receiver.type
        from src.analyzer.types import CollectionType

        if isinstance(receiver_type, MapType) and node.children:
            member = node.children[0]
            if member.type != ASTType.CALL_EXPRESSION or str(member.value) not in {"get", "set"}:
                self._raise_error(f"Unknown map member '{member.value}'", member)
            arguments = [self._safe_visit(child) for child in member.children]
            if member.value == "get":
                if len(arguments) != 2:
                    self._raise_error("map.get expects key and default arguments", member)
                if not can_assign(receiver_type.key, self._node_type(arguments[0])):
                    self._raise_error("map.get key type mismatch", arguments[0], TypeMismatchError)
                if not can_assign(receiver_type.value, self._node_type(arguments[1])):
                    self._raise_error("map.get default type mismatch", arguments[1], TypeMismatchError)
                result_type = receiver_type.value
            else:
                if len(arguments) != 2:
                    self._raise_error("map.set expects key and value arguments", member)
                if not can_assign(receiver_type.key, self._node_type(arguments[0])):
                    self._raise_error("map.set key type mismatch", arguments[0], TypeMismatchError)
                if not can_assign(receiver_type.value, self._node_type(arguments[1])):
                    self._raise_error("map.set value type mismatch", arguments[1], TypeMismatchError)
                result_type = NONE
            self._record_type(member, result_type)
            self._record_type(node, result_type)
            return node

        if isinstance(receiver_type, CollectionType) and node.children:
            member = node.children[0]
            if member.type != ASTType.CALL_EXPRESSION or str(member.value) not in {"append", "get", "len"}:
                self._raise_error(f"Unknown collection member '{member.value}'", member)
            arguments = [self._safe_visit(child) for child in member.children]
            if member.value == "append":
                if len(arguments) != 1 or not can_assign(receiver_type.element, self._node_type(arguments[0])):
                    self._raise_error(
                        "list.append expects one element of the collection type", member, TypeMismatchError
                    )
                result_type = NONE
            elif member.value == "get":
                if len(arguments) != 1 or self._node_type(arguments[0]) not in {INT8, INT32, INT64}:
                    self._raise_error("list.get expects one integer index", member, TypeMismatchError)
                result_type = receiver_type.element
            else:
                if arguments:
                    self._raise_error("collection.len expects no arguments", member)
                result_type = INT64
            self._record_type(member, result_type)
            self._record_type(node, result_type)
            return node
        class_symbol = self.current_scope.lookup(receiver_type.name) if hasattr(receiver_type, "name") else None
        if not isinstance(class_symbol, ClassSymbol):
            self._raise_error(f"Type '{receiver_type}' has no members", node)
        if not node.children:
            self._record_type(node, receiver_type)
            return node
        member = node.children[0]
        member_name = str(member.value)
        if isinstance(member, ASTNode) and member.type == ASTType.CALL_EXPRESSION:
            method = self._find_method(class_symbol, member_name)
            if method is None:
                self._raise_error(f"Unknown member '{member_name}' on '{class_symbol.name}'", member)
            if method.is_static and not isinstance(receiver, ClassSymbol):
                self._raise_error(f"Static method '{member_name}' must be called on its class", member)
            self._check_call(member, method.type, bound=not method.is_static)
            self._record_type(member, method.type.returns)
            self._record_type(node, method.type.returns)
            return node
        attribute = self._find_attribute(class_symbol, member_name)
        if attribute is None:
            self._raise_error(f"Unknown member '{member_name}' on '{class_symbol.name}'", member)
        self._record_type(member, attribute.type)
        self._record_type(node, attribute.type)
        return node

    def _find_method(self, class_symbol: ClassSymbol, name: str) -> FunctionSymbol | None:
        method = class_symbol.methods.get(name)
        if method is not None:
            return method
        for base_name in class_symbol.bases:
            base = self.current_scope.lookup(base_name)
            if isinstance(base, ClassSymbol):
                method = self._find_method(base, name)
                if method is not None:
                    return method
        return None

    def _find_attribute(self, class_symbol: ClassSymbol, name: str) -> VariableSymbol | None:
        attribute = class_symbol.attributes.get(name)
        if attribute is not None:
            return attribute
        for base_name in class_symbol.bases:
            base = self.current_scope.lookup(base_name)
            if isinstance(base, ClassSymbol):
                attribute = self._find_attribute(base, name)
                if attribute is not None:
                    return attribute
        return None

    def _check_call(self, node: ASTNode, signature: FunctionType, *, bound: bool = True) -> None:
        arguments = [self._safe_visit(child) for child in node.children]
        parameters = signature.parameters[1:] if bound and signature.parameters else signature.parameters
        if parameters == (CALLABLE,):
            return
        if len(arguments) != len(parameters):
            self._raise_error(
                f"Function expects {len(parameters)} arguments, got {len(arguments)}",
                node,
            )
        for argument, expected in zip(arguments, parameters, strict=False):
            if not can_assign(expected, self._node_type(argument)):
                self._raise_error("Call argument type mismatch", argument, TypeMismatchError)
