"""Junction type construction and contextual analysis."""

from __future__ import annotations

from copy import deepcopy

from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol, RecordSymbol, VariableSymbol
from src.analyzer.types import (
    ArrayType,
    BOOL,
    BYTE,
    CHAR,
    ClassType,
    CollectionType,
    COMPLEX,
    EntryType,
    FLOAT32,
    FLOAT64,
    FunctionType,
    GenericType,
    INT8,
    INT32,
    INT64,
    IteratorType,
    NONE,
    JunctionType,
    MapType,
    OptionType,
    ProtocolType,
    ResultType,
    RecordType,
    SemanticType,
    STRING,
    TupleType,
    UnionType,
    UnknownType,
    can_assign,
    common_type,
)
from src.lexer.token import TokenKeyword, TokenOperator
from src.parser.schema import ASTNode, ASTType


class JunctionAnalyzerMixin:
    def _type_from_ast(self, node: ASTNode) -> SemanticType:
        if node.type == ASTType.JUNCTION_TYPE:
            members = tuple(self._type_from_ast(child) for child in node.children)
            return JunctionType(self._junction_mode(node.value), members)
        return super()._type_from_ast(node)

    def _visit_BinaryExpression(self, node: ASTNode) -> ASTNode:
        left = self._safe_visit(node.children[0])
        left_type = self._node_type(left)
        left_integer = self._constant_integer(left)  # type: ignore[attr-defined]
        previous_expected = self._expected_expression_type
        if isinstance(left_type, ResultType):
            self._expected_expression_type = left_type
        logical = node.type == ASTType.LOGICAL_EXPRESSION
        symbols = self._written_constant_symbols([node.children[1]]) if logical else []  # type: ignore[attr-defined]
        before = [symbol.compile_time_integer for symbol in symbols]
        try:
            right = self._safe_visit(node.children[1])
        finally:
            self._expected_expression_type = previous_expected
        right_type = self._node_type(right)
        right_integer = self._constant_integer(right)  # type: ignore[attr-defined]
        if logical and left_type == BOOL and right_type == BOOL:
            literal = str(left.value).lower() if left.type == ASTType.BOOLEAN_LITERAL else None
            operator = node.value.value if isinstance(node.value, (TokenOperator, TokenKeyword)) else str(node.value)
            if operator.lower() in {"and", "or"}:
                skipped = (operator.lower() == "and" and literal == "false") or (
                    operator.lower() == "or" and literal == "true"
                )
                for symbol, original in zip(symbols, before, strict=True):
                    if skipped:
                        self._set_compile_time_integer(symbol, original)  # type: ignore[attr-defined]
                    elif literal is None and symbol.compile_time_integer != original:
                        self._set_compile_time_integer(symbol, None)  # type: ignore[attr-defined]
        if isinstance(left_type, UnknownType) or isinstance(right_type, UnknownType):
            return self._record_type(node, UnknownType("junction operation operand")) and node

        operator = node.value.value if isinstance(node.value, (TokenOperator, TokenKeyword)) else str(node.value)
        operator = operator.lower()
        if (
            operator in {"/", "//", "%"}
            and right.type in {ASTType.INTEGER_LITERAL, ASTType.FLOAT_LITERAL}
            and float(str(right.value).replace("_", "")) == 0
        ):
            self._raise_error("Division by zero", node, TypeMismatchError)
        result_type = self._distribute_binary_type(operator.lower(), left_type, right_type, node)
        if node.type == ASTType.LOGICAL_EXPRESSION:
            node.children = [left, right]
            return self._record_type(node, result_type) and node
        result = ASTNode(
            type=ASTType.BINARY_EXPRESSION,
            value=[
                left.value,
                node.value.value if isinstance(node.value, TokenOperator) else node.value,
                right.value,
            ],
            token=node.token,
            children=node.children,
            metadata={"operand_integers": (left_integer, right_integer)},
        )
        node.metadata["operand_integers"] = (left_integer, right_integer)
        self._record_type(node, result_type)
        self._record_type(result, result_type)
        return result

    def _distribute_binary_type(
        self, operator: str, left: SemanticType, right: SemanticType, node: ASTNode
    ) -> SemanticType:
        left_members = left.members if isinstance(left, JunctionType) else (left,)
        right_members = right.members if isinstance(right, JunctionType) else (right,)
        if isinstance(left, JunctionType):
            mode = left.mode
        elif isinstance(right, JunctionType):
            mode = right.mode
        else:
            return self._binary_result(operator, left, right, node)
        results = tuple(
            self._distribute_binary_type(operator, left_member, right_member, node)
            for left_member in left_members
            for right_member in right_members
        )
        return JunctionType(mode, results)

    def _visit_UnaryExpression(self, node: ASTNode) -> ASTNode:
        operand_node = node.children[0]
        if operand_node.type == ASTType.CLASS_MEMBER_ACCESS:
            operand = self._safe_visit(operand_node)
            if not isinstance(self._node_type(operand), JunctionType):
                return super()._visit_UnaryExpression(node)
        else:
            if not self._is_junction_expression(operand_node):
                return super()._visit_UnaryExpression(node)
            operand = self._safe_visit(operand_node)
        if node.value in {TokenOperator.INCREMENT, TokenOperator.DECREMENT}:
            symbol = self.current_scope.lookup(str(operand_node.value))
            if operand_node.type == ASTType.IDENTIFIER:
                if not isinstance(symbol, VariableSymbol) or not symbol.is_mutable:
                    self._raise_error("Postfix increment requires mutable junction identifier", node, TypeMismatchError)
            elif operand_node.type == ASTType.CLASS_MEMBER_ACCESS:
                if operand_node.metadata.get("module_member"):
                    module_symbol = operand_node.metadata.get("resolved_symbol")
                    if not isinstance(module_symbol, VariableSymbol) or not module_symbol.is_mutable:
                        self._raise_error("Postfix increment requires mutable module junction", node, TypeMismatchError)
                elif (
                    operand_node.metadata.get("junction_receiver_expression")
                    or len(operand_node.children) != 1
                    or operand_node.children[0].children
                ):
                    self._raise_error(
                        "Postfix increment requires direct mutable junction field", node, TypeMismatchError
                    )
                if not operand_node.metadata.get("module_member"):
                    receiver_type = getattr(symbol, "type", None)
                    base_type = receiver_type.base if isinstance(receiver_type, GenericType) else receiver_type
                    field_name = str(operand_node.children[0].value)
                    if isinstance(base_type, ClassType):
                        owner = self.current_scope.lookup(base_type.name) or self._lookup_symbol_by_codegen_name(
                            base_type.name
                        )
                        attribute = self._find_attribute(owner, field_name) if isinstance(owner, ClassSymbol) else None
                    elif isinstance(base_type, ProtocolType):
                        owner = self.current_scope.lookup(base_type.name) or self._lookup_symbol_by_codegen_name(
                            base_type.name
                        )
                        attribute = owner.attributes.get(field_name) if isinstance(owner, ProtocolSymbol) else None
                    else:
                        attribute = None
                    if attribute is None or not attribute.is_mutable:
                        self._raise_error("Postfix increment requires mutable junction field", node, TypeMismatchError)
            else:
                self._raise_error("Postfix increment requires mutable junction target", node, TypeMismatchError)
        result_type = self._distribute_unary_type(node.value, self._node_type(operand), node)
        return self._record_type(node, result_type) and node

    def _visit_IndexExpression(self, node: ASTNode) -> ASTNode:
        reference, raw_argument = node.children
        symbol = self.current_scope.lookup(str(reference.value)) if reference.type == ASTType.IDENTIFIER else None
        argument = self._ambiguous_type_argument(raw_argument)
        source = None
        if reference.type == ASTType.CLASS_MEMBER_ACCESS and argument is not None:
            source = self._safe_visit(reference)
            symbol = source.metadata.get("resolved_symbol") if source.metadata.get("module_member") else None
            if isinstance(symbol, FunctionSymbol) and symbol.type_parameters:
                if self._has_value_type_argument(argument):
                    self._raise_error(
                        "Generic type argument must name a type, not a value", argument, TypeMismatchError
                    )
                member = reference
                while member.children and member.children[0].type == ASTType.CLASS_MEMBER_ACCESS:
                    member = member.children[0]
                member.metadata["type_arguments"] = (argument,)
                node.type = ASTType.CLASS_MEMBER_ACCESS
                node.value = reference.value
                node.token = reference.token
                node.children = reference.children
                node.metadata.update(reference.metadata)
                return self.visit(node)
        if isinstance(symbol, (FunctionSymbol, ClassSymbol)) and symbol.type_parameters and argument is not None:
            if self._has_value_type_argument(argument):
                self._raise_error("Generic type argument must name a type, not a value", argument, TypeMismatchError)
            node.type = ASTType.IDENTIFIER
            node.value = reference.value
            node.token = reference.token
            node.children = []
            node.metadata["type_arguments"] = (argument,)
            if isinstance(symbol, ClassSymbol):
                node.metadata["resolved_symbol"] = symbol
                return self._record_type(node, symbol.type) and node
            return self.visit(node)
        if source is None:
            source = self._safe_visit(reference)
        index = self._safe_visit(node.children[1])
        source_type = self._node_type(source)
        index_type = self._node_type(index)
        if not isinstance(source_type, JunctionType):
            self._raise_error("Indexing is currently supported only for junctions", node, TypeMismatchError)
        if index_type not in {BYTE, INT8, INT32, INT64}:
            self._raise_error("Junction index must be an integer", node, TypeMismatchError)
        return self._record_type(node, JunctionType(source_type.mode, source_type.members)) and node

    def _has_value_type_argument(self, node: ASTNode) -> bool:
        if node.type == ASTType.IDENTIFIER and self._lookup_type_parameter(str(node.value)) is None:
            if isinstance(self.current_scope.lookup(str(node.value)), VariableSymbol):
                return True
        return any(self._has_value_type_argument(child) for child in node.children)

    @classmethod
    def _ambiguous_type_argument(cls, node: ASTNode) -> ASTNode | None:
        if node.type == ASTType.IDENTIFIER:
            arguments = node.metadata.get("type_arguments")
            return (
                ASTNode(type=ASTType.GENERIC_TYPE, value=node.value, children=list(arguments), token=node.token)
                if arguments
                else node
            )
        if node.type == ASTType.INDEX_EXPRESSION and node.children[0].type == ASTType.IDENTIFIER:
            argument = cls._ambiguous_type_argument(node.children[1])
            if argument is not None:
                reference = node.children[0]
                return ASTNode(
                    type=ASTType.GENERIC_TYPE, value=reference.value, children=[argument], token=reference.token
                )
        return None

    def _is_junction_expression(self, node: ASTNode) -> bool:
        pending = [node]
        while pending:
            current = pending.pop()
            if self._is_junction_node(current):
                return True
            if current.type != ASTType.IDENTIFIER:
                pending.extend(reversed(current.children))
            receiver = current.metadata.get("junction_receiver_expression")
            if receiver is not None:
                pending.append(receiver)
        return False

    def _is_junction_node(self, node: ASTNode) -> bool:
        if node.type == ASTType.JUNCTION_LITERAL:
            return True
        if node.type == ASTType.SPREAD_EXPRESSION and node.children:
            source = node.children[0]
            if source.type in {ASTType.IDENTIFIER, ASTType.CALL_EXPRESSION}:
                symbol = self.current_scope.lookup(str(source.value))  # type: ignore[attr-defined]
                source_type = getattr(symbol, "type", None)
                if isinstance(source_type, FunctionType):
                    source_type = source_type.returns
            elif source.type == ASTType.CLASS_MEMBER_ACCESS:
                symbol = self.current_scope.lookup(str(source.value))
                source_type = getattr(symbol, "type", None)
                member = source.children[0] if source.children else None
                while member is not None:
                    base = source_type.base if isinstance(source_type, GenericType) else source_type
                    owner = self.current_scope.lookup(base.name) if isinstance(base, (RecordType, ClassType)) else None  # type: ignore[attr-defined]
                    if isinstance(owner, ClassSymbol):
                        field = self._find_attribute(owner, str(member.value))  # type: ignore[attr-defined]
                        if field is None:
                            source_type = None
                            break
                        source_type = self._member_type(owner, source_type, str(member.value))  # type: ignore[attr-defined]
                        member = member.children[0] if member.children else None
                        continue
                    if not isinstance(owner, RecordSymbol):
                        source_type = None
                        break
                    field = owner.fields.get(str(member.value))
                    if field is None:
                        source_type = None
                        break
                    bindings = (
                        dict(zip(owner.type_parameters, source_type.arguments, strict=True))
                        if isinstance(source_type, GenericType)
                        else {}
                    )
                    source_type = self._substitute_type(field.type, bindings)
                    member = member.children[0] if member.children else None
            else:
                source_type = None
            if isinstance(source_type, TupleType) and any(
                isinstance(element, JunctionType) for element in source_type.elements
            ):
                return True
        if node.type == ASTType.CLASS_MEMBER_ACCESS:
            symbol = self.current_scope.lookup(str(node.value))
            if isinstance(getattr(symbol, "type", None), JunctionType):
                return True
        if node.type == ASTType.IDENTIFIER:
            symbol = self.current_scope.lookup(str(node.value))
            return isinstance(getattr(symbol, "type", None), JunctionType)
        if node.type == ASTType.CALL_EXPRESSION:
            symbol = node.metadata.get("resolved_symbol") or self.current_scope.lookup(str(node.value))
            if isinstance(symbol, FunctionSymbol) and isinstance(symbol.type.returns, JunctionType):
                return True
        return False

    def _distribute_unary_type(self, operator, operand_type: SemanticType, node: ASTNode) -> SemanticType:
        if isinstance(operand_type, JunctionType):
            return JunctionType(
                operand_type.mode,
                tuple(self._distribute_unary_type(operator, member, node) for member in operand_type.members),
            )
        if operator == TokenKeyword.NOT:
            if operand_type != BOOL:
                self._raise_error("Unary 'not' requires bool", node, TypeMismatchError, code="E0300")
            return BOOL
        if operator in {TokenOperator.INCREMENT, TokenOperator.DECREMENT}:
            if operand_type not in {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}:
                self._raise_error("Postfix increment requires numeric junction members", node, TypeMismatchError)
            return operand_type
        if operator == TokenOperator.MINUS:
            if operand_type == BYTE or operand_type not in {INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}:
                self._raise_error("Unary '-' requires signed numeric operand", node, TypeMismatchError, code="E0300")
            return operand_type
        if operator == TokenOperator.TILDE:
            if operand_type not in {INT8, INT32, INT64}:
                self._raise_error("Unary '~' requires integer operand", node, TypeMismatchError, code="E0300")
            return operand_type
        self._raise_error(f"Unsupported unary operator '{operator}' on junction", node, TypeMismatchError)

    def _visit_JunctionLiteral(self, node: ASTNode) -> ASTNode:
        mode = self._junction_mode(node.value)
        contextual = getattr(self, "_junction_expression_contexts", {}).get(id(node))
        expected = contextual or self._expected_expression_type
        expected_junction = expected if isinstance(expected, JunctionType) else None
        expected_has_type_parameters = (
            self._contains_type_parameter(expected_junction) if expected_junction is not None else False
        )
        if expected_junction is not None and expected_junction.mode != mode:
            self._raise_error(
                f"Cannot initialize {expected_junction.mode} junction with {mode} constructor",
                node,
                TypeMismatchError,
            )
        if not node.children:
            if expected_junction is None:
                self._raise_error(f"Empty {mode} junction requires an expected type", node, TypeMismatchError)
            node.metadata["junction_resolved_member_types"] = ()
            return self._record_type(node, expected_junction) and node

        member_types: list[SemanticType] = []
        resolved_member_types: list[SemanticType] = []
        for child in node.children:
            previous_expected = self._expected_expression_type
            if (
                expected_junction is not None
                and len(expected_junction.members) == 1
                and not expected_has_type_parameters
            ):
                self._expected_expression_type = expected_junction.members[0]
            elif (
                expected_junction is not None
                and not expected_has_type_parameters
                and child.type == ASTType.JUNCTION_LITERAL
            ):
                compatible = [
                    member
                    for member in expected_junction.members
                    if isinstance(member, JunctionType) and member.mode == self._junction_mode(child.value)
                ]
                if len(compatible) == 1:
                    self._expected_expression_type = compatible[0]
            try:
                visited = self._safe_visit(child)
            finally:
                self._expected_expression_type = previous_expected
            member_type = self._node_type(visited)
            if isinstance(member_type, UnknownType):
                self._raise_error(f"Cannot infer junction member type: {member_type.reason}", child, TypeMismatchError)
            if self._junction_contains_union(member_type):
                self._raise_error(f"{member_type} is not supported as a junction member", child, TypeMismatchError)
            if expected_junction is not None and not expected_has_type_parameters:
                resolved_type = next(
                    (
                        allowed
                        for allowed in expected_junction.members
                        if self._junction_member_assignable(allowed, member_type, child)
                        and (
                            member_type == NONE
                            and isinstance(allowed, OptionType)
                            or isinstance(member_type, FunctionType)
                            and isinstance(allowed, FunctionType)
                            or self._can_lower_junction_retype(member_type, allowed)
                        )
                    ),
                    None,
                )
                if resolved_type is None:
                    self._raise_error(
                        f"Junction member type {member_type} is not allowed by {expected_junction}",
                        child,
                        TypeMismatchError,
                    )
                if child.type == ASTType.JUNCTION_LITERAL and isinstance(resolved_type, JunctionType):
                    self._expected_expression_type = resolved_type
                    try:
                        self._safe_visit(child)
                    finally:
                        self._expected_expression_type = previous_expected
                resolved_member_types.append(resolved_type)
            else:
                member_types.append(member_type)
                resolved_member_types.append(member_type)

        result_type = (
            expected_junction
            if expected_junction is not None and not expected_has_type_parameters
            else JunctionType(mode, tuple(member_types))
        )
        node.metadata["junction_resolved_member_types"] = tuple(resolved_member_types)
        return self._record_type(node, result_type) and node

    def _junction_contains_union(self, semantic_type: SemanticType) -> bool:
        if isinstance(semantic_type, UnionType):
            return True
        if isinstance(semantic_type, JunctionType):
            return any(self._junction_contains_union(member) for member in semantic_type.members)
        if isinstance(semantic_type, TupleType):
            return any(self._junction_contains_union(element) for element in semantic_type.elements)
        if isinstance(semantic_type, ResultType):
            return self._junction_contains_union(semantic_type.success) or self._junction_contains_union(
                semantic_type.error
            )
        if isinstance(semantic_type, MapType):
            return self._junction_contains_union(semantic_type.key) or self._junction_contains_union(
                semantic_type.value
            )
        if isinstance(semantic_type, OptionType):
            return self._junction_contains_union(semantic_type.inner)
        if isinstance(semantic_type, (IteratorType, ArrayType, CollectionType)):
            return self._junction_contains_union(semantic_type.element)
        return False

    def _visit_declaration(self, node: ASTNode, *, is_mutable: bool) -> None:
        declared_type = self._declared_type(node.value)
        if not isinstance(declared_type, JunctionType) or not node.children:
            return super()._visit_declaration(node, is_mutable=is_mutable)
        contexts = getattr(self, "_junction_expression_contexts", None)
        if contexts is None:
            contexts = {}
            self._junction_expression_contexts = contexts
        value_node = node.children[0]
        contexts[id(value_node)] = declared_type
        try:
            return super()._visit_declaration(node, is_mutable=is_mutable)
        finally:
            contexts.pop(id(value_node), None)

    def _visit_ClassAttribute(self, node: ASTNode, class_symbol) -> None:
        declared_type = self._type_from_ast(node.value.declared_type) if node.value.declared_type is not None else None
        if not isinstance(declared_type, JunctionType) or not node.children:
            return super()._visit_ClassAttribute(node, class_symbol)
        contexts = getattr(self, "_junction_expression_contexts", None)
        if contexts is None:
            contexts = {}
            self._junction_expression_contexts = contexts
        value_node = node.children[0]
        contexts[id(value_node)] = declared_type
        try:
            return super()._visit_ClassAttribute(node, class_symbol)
        finally:
            contexts.pop(id(value_node), None)

    def _is_assignable(self, target: SemanticType, value: SemanticType, node: ASTNode | None = None) -> bool:
        if (
            isinstance(target, OptionType)
            and isinstance(value, OptionType)
            and (isinstance(target.inner, JunctionType) or isinstance(value.inner, JunctionType))
        ):
            return target.inner == value.inner
        if isinstance(target, JunctionType):
            return (
                isinstance(value, JunctionType)
                and target.mode == value.mode
                and all(
                    any(
                        self._junction_member_assignable(allowed, member, node)
                        and self._can_lower_junction_retype(member, allowed)
                        for allowed in target.members
                    )
                    for member in value.members
                )
            )
        if getattr(self, "_junction_call_binding", False) and isinstance(value, JunctionType) and target != BOOL:
            if (
                isinstance(target, ProtocolType)
                or isinstance(target, GenericType)
                and isinstance(target.base, ProtocolType)
            ) and any(
                isinstance(member, RecordType)
                or isinstance(member, GenericType)
                and isinstance(member.base, RecordType)
                for member in value.members
            ):
                self._raise_error(
                    "Distributed record members cannot be converted to protocol parameters", node, TypeMismatchError
                )
            return all(self._is_assignable(target, member, node) for member in value.members)
        if target == BOOL and self._junction_contains_only_bools(value):
            return True
        return super()._is_assignable(target, value, node)

    def _junction_member_assignable(
        self, allowed: SemanticType, member: SemanticType, node: ASTNode | None = None
    ) -> bool:
        try:
            return self._is_assignable(allowed, member, node)
        except SemanticError as error:
            if error.code != "E0305":
                raise
            return False

    def _can_lower_junction_retype(self, source: SemanticType, target: SemanticType) -> bool:
        if source == target:
            return True
        numeric = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}
        if source in numeric and target in numeric:
            return can_assign(target, source)
        if isinstance(source, JunctionType) and isinstance(target, JunctionType):
            return source.mode == target.mode and all(
                any(
                    self._junction_member_assignable(allowed, member)
                    and self._can_lower_junction_retype(member, allowed)
                    for allowed in target.members
                )
                for member in source.members
            )
        if isinstance(source, TupleType) and isinstance(target, TupleType):
            return (
                not source.variadic
                and not target.variadic
                and len(source.elements) == len(target.elements)
                and all(
                    left == right
                    or left in numeric
                    and right in numeric
                    and can_assign(right, left)
                    or (
                        isinstance(left, ClassType)
                        or isinstance(left, GenericType)
                        and isinstance(left.base, ClassType)
                    )
                    and (
                        isinstance(right, ClassType)
                        or isinstance(right, GenericType)
                        and isinstance(right.base, ClassType)
                    )
                    and self._can_lower_junction_retype(left, right)
                    or isinstance(left, OptionType)
                    and isinstance(right, OptionType)
                    and left.inner in numeric
                    and right.inner in numeric
                    and can_assign(right.inner, left.inner)
                    for left, right in zip(source.elements, target.elements, strict=True)
                )
            )
        if isinstance(source, ResultType) and isinstance(target, ResultType):
            error_target = target.error
            while isinstance(error_target, OptionType):
                error_target = error_target.inner
            if source.error != target.error and (
                isinstance(error_target, ProtocolType)
                or isinstance(error_target, GenericType)
                and isinstance(error_target.base, ProtocolType)
            ):
                return False
            return all(
                left == right
                or left in numeric
                and right in numeric
                and can_assign(right, left)
                or (isinstance(left, ClassType) or isinstance(left, GenericType) and isinstance(left.base, ClassType))
                and self._can_lower_junction_retype(left, right)
                or isinstance(left, OptionType)
                and isinstance(right, OptionType)
                and self._can_lower_junction_retype(left, right)
                for left, right in ((source.success, target.success), (source.error, target.error))
            )
        if isinstance(source, OptionType) and isinstance(target, OptionType):
            return self._can_lower_junction_retype(source.inner, target.inner) and (
                isinstance(source.inner, (OptionType, ClassType))
                or isinstance(source.inner, GenericType)
                and isinstance(source.inner.base, ClassType)
                or source.inner in numeric
            )
        if isinstance(source, (IteratorType, ArrayType, CollectionType)) and isinstance(
            target, (IteratorType, ArrayType, CollectionType)
        ):
            return (
                type(source) is type(target)
                and not isinstance(source.element, JunctionType)
                and not isinstance(target.element, JunctionType)
                and (
                    not isinstance(source, IteratorType)
                    or not self._contains_complex_value(source.element)
                    and not self._contains_complex_value(target.element)
                )
                and (
                    not isinstance(source, ArrayType)
                    or not isinstance(target, ArrayType)
                    or source.length == target.length
                )
                and (
                    not isinstance(source, CollectionType)
                    or not isinstance(target, CollectionType)
                    or source.name.split("[", 1)[0] == target.name.split("[", 1)[0]
                )
                and self._can_lower_junction_retype(source.element, target.element)
            )
        if isinstance(source, MapType) and isinstance(target, MapType):
            return (
                not any(isinstance(item, JunctionType) for item in (source.key, source.value, target.key, target.value))
                and self._can_lower_junction_retype(source.key, target.key)
                and self._can_lower_junction_retype(source.value, target.value)
            )
        if isinstance(source, ClassType) and isinstance(target, GenericType) and isinstance(target.base, ClassType):
            source_symbol = self.current_scope.lookup(source.name) or self._lookup_symbol_by_codegen_name(source.name)
            target_symbol = self.current_scope.lookup(target.base.name) or self._lookup_symbol_by_codegen_name(
                target.base.name
            )
            if not isinstance(source_symbol, ClassSymbol) or not isinstance(target_symbol, ClassSymbol):
                return False
            bindings = self._base_type_bindings(source_symbol, target_symbol.name, source)
            return tuple(bindings.get(name) for name in target_symbol.type_parameters) == target.arguments
        return (
            isinstance(source, ClassType) or isinstance(source, GenericType) and isinstance(source.base, ClassType)
        ) and self._is_assignable(target, source)

    def _visit_ClassMemberAccess(self, node: ASTNode) -> ASTNode:
        receiver_expression = node.metadata.get("junction_receiver_expression")
        if receiver_expression is not None:
            receiver_expression = self._safe_visit(receiver_expression)
            receiver_type = self._node_type(receiver_expression)
            node.metadata["junction_receiver_type"] = receiver_type
            receiver = None
            if not isinstance(receiver_type, JunctionType):
                node.metadata["receiver_type"] = receiver_type
                node.metadata["scalar_temporary_receiver"] = True
        else:
            receiver = self.current_scope.lookup(str(node.value))
            receiver_type = node.metadata.get("receiver_type")
            if receiver_type is None and receiver is not None:
                receiver_type = receiver.type
        if not isinstance(receiver_type, JunctionType):
            member = node.children[0] if node.children else None
            nested_member = member
            while (
                nested_member is not None
                and nested_member.type == ASTType.CLASS_MEMBER_ACCESS
                and nested_member.children
            ):
                nested_member = nested_member.children[0]
            if (
                receiver_expression is None
                and member is not nested_member
                and nested_member is not None
                and nested_member.type == ASTType.CALL_EXPRESSION
                and self._is_junction_expression(nested_member)
            ):
                receiver_node = deepcopy(node)
                field = receiver_node
                while field.children and field.children[0].type == ASTType.CLASS_MEMBER_ACCESS:
                    field = field.children[0]
                field.children = []
                node.value = f"__junction_receiver_{id(node)}"
                node.children = [nested_member]
                node.metadata["junction_receiver_expression"] = receiver_node
                return self._visit_ClassMemberAccess(node)
            class_type = receiver_type.base if isinstance(receiver_type, GenericType) else receiver_type
            scalar_instance_method = (
                (
                    isinstance(receiver, VariableSymbol)
                    or node.value == "$safe_receiver"
                    or receiver_expression is not None
                )
                and isinstance(class_type, (ClassType, ProtocolType))
                and member is not None
                and member.type == ASTType.CALL_EXPRESSION
            )
            if not scalar_instance_method:
                return super()._visit_ClassMemberAccess(node)
            assert member is not None
            previous_binding = getattr(self, "_junction_call_binding", False)
            self._junction_call_binding = True
            try:
                visited = super()._visit_ClassMemberAccess(node)
            finally:
                self._junction_call_binding = previous_binding
            if "bound_argument_source_indices" not in member.metadata:
                return visited
            bound_types = member.metadata.get("bound_argument_types", ())
            bound_arguments = member.metadata.get("bound_arguments", ())
            source_indices = member.metadata.get("bound_argument_source_indices", ())
            distributed = []
            source_arguments = [
                argument
                for child in member.children
                for argument in (child.metadata["spread_items"] if child.type == ASTType.SPREAD_EXPRESSION else [child])
            ]
            for source_index, source_argument in enumerate(source_arguments):
                argument = (
                    source_argument.children[0] if source_argument.type == ASTType.NAMED_ARGUMENT else source_argument
                )
                parameter_index = source_indices[source_index]
                argument_type = self._node_type(argument)
                parameter_type = bound_types[parameter_index]
                if (
                    isinstance(argument_type, JunctionType)
                    and not isinstance(parameter_type, JunctionType)
                    and parameter_type != BOOL
                ):
                    distributed.append((parameter_index, argument_type))
            if not distributed:
                return visited
            names = member.metadata.get("bound_argument_names", ())
            defaults = member.metadata.get("bound_argument_defaults", ())
            if any(
                is_default and self._junction_default_references(bound_arguments[index], names)
                for index, is_default in enumerate(defaults)
            ):
                self._raise_error(
                    "Distributed method calls cannot use parameter-dependent defaults", node, TypeMismatchError
                )
            if any(
                is_default and self._junction_default_references(bound_arguments[index], names, include_receiver=True)
                for index, is_default in enumerate(defaults)
            ):
                self._raise_error(
                    "Distributed method calls cannot use receiver-dependent defaults", node, TypeMismatchError
                )
            combinations = [()]
            for _, junction_type in distributed:
                combinations = [(*combo, member) for combo in combinations for member in junction_type.members]
            mode = distributed[0][1].mode
            result_type = JunctionType(
                mode,
                tuple(self._junction_nested_call_result(members, self._node_type(member)) for members in combinations),
            )
            member.metadata["junction_distributed_arguments"] = tuple(index for index, _ in distributed)
            member.metadata["junction_argument_modes"] = tuple(
                (index, junction_type.mode) for index, junction_type in distributed
            )
            member.metadata["junction_result_mode"] = mode
            node.metadata["junction_scalar_receiver_distributed"] = True
            node.metadata["junction_scalar_receiver_type"] = receiver_type
            self._record_type(member, result_type)
            self._record_type(visited, result_type)
            return visited

        member = node.children[0] if node.children else None
        nested_member = member
        while (
            nested_member is not None and nested_member.type == ASTType.CLASS_MEMBER_ACCESS and nested_member.children
        ):
            nested_member = nested_member.children[0]
        if member is not None and member.type != ASTType.CALL_EXPRESSION and nested_member is not None:
            if nested_member.type == ASTType.CALL_EXPRESSION:
                receiver_node = deepcopy(node)
                field = receiver_node
                while field.children and field.children[0].type == ASTType.CLASS_MEMBER_ACCESS:
                    field = field.children[0]
                field.children = []
                node.value = f"__junction_receiver_{id(node)}"
                node.children = [nested_member]
                node.metadata["junction_receiver_expression"] = receiver_node
                return self._visit_ClassMemberAccess(node)

        plan, result_type = self._analyze_junction_member_access(node, receiver_type)
        if (
            node.children
            and node.children[0].type == ASTType.CALL_EXPRESSION
            and plan[0] == "junction"
            and any(child_plan[0] == "junction" for child_plan in plan[2])
        ):

            def leaf_calls(branch):
                if branch[0] == "member":
                    return [branch[2].children[0]]
                return [call for child in branch[2] for call in leaf_calls(child)]

            calls = leaf_calls(plan)
            signatures = [tuple(call.metadata.get("bound_argument_types", ())) for call in calls]
            if any(signature != signatures[0] for signature in signatures[1:]):
                self._raise_error("Junction methods require compatible signatures", node, TypeMismatchError)
            first_call = calls[0]
            first_names = first_call.metadata.get("bound_argument_names", ())
            first_indices = first_call.metadata.get("bound_argument_source_indices", ())
            first_omitted = [index for index in range(len(first_names)) if index not in first_indices]

            nested_defaults = []
            for call in calls:
                arguments = call.metadata.get("bound_arguments", ())
                names = call.metadata.get("bound_argument_names", ())
                omitted_defaults = tuple(
                    sorted(
                        (names[index], self._junction_default_shape(argument))
                        for index, (argument, is_default) in enumerate(
                            zip(arguments, call.metadata.get("bound_argument_defaults", ()), strict=True)
                        )
                        if is_default
                    )
                )
                if any(
                    is_default and self._junction_default_references(argument, names, include_receiver=True)
                    for argument, is_default in zip(
                        arguments, call.metadata.get("bound_argument_defaults", ()), strict=True
                    )
                ):
                    self._raise_error("Nested junction methods cannot use dependent defaults", node, TypeMismatchError)
                if (
                    first_omitted or any(arg.type == ASTType.NAMED_ARGUMENT for arg in node.children[0].children)
                ) and any(name not in names for name in first_names):
                    self._raise_error("Junction methods require compatible parameter names", node, TypeMismatchError)
                member_indices = call.metadata.get("bound_argument_source_indices", ())
                argument_order = [0, *(index + 1 for index in member_indices)]
                argument_order.extend(names.index(first_names[index]) + 1 for index in first_omitted)
                call.metadata["junction_method_argument_order"] = tuple(argument_order)
                nested_defaults.append(omitted_defaults)
            if any(default != nested_defaults[0] for default in nested_defaults[1:]):
                self._raise_error(
                    "Junction methods require identical defaults for omitted arguments", node, TypeMismatchError
                )
            node.children[0].metadata.update(first_call.metadata)
            if first_omitted or any(arg.type == ASTType.NAMED_ARGUMENT for arg in node.children[0].children):
                node.children[0].metadata["junction_named_binding"] = True
            specializations = []
            for call in calls:
                type_arguments = tuple(call.metadata.get("resolved_type_arguments", ()))
                if type_arguments:
                    specializations.append(
                        (
                            call.metadata.get("receiver_class"),
                            str(node.children[0].value),
                            type_arguments,
                            call.metadata.get("resolved_method_owner"),
                            call.metadata.get("virtual_slot_root"),
                        )
                    )
            if specializations:
                node.children[0].metadata["junction_member_method_specializations"] = tuple(specializations)
            for source_argument, analyzed_argument in zip(node.children[0].children, first_call.children, strict=True):
                self._copy_analyzed_node(source_argument, analyzed_argument)
            distributed = []
            source_indices = first_call.metadata.get("bound_argument_source_indices", ())
            parameter_types = first_call.metadata.get("bound_argument_types", ())
            source_arguments = [
                argument
                for child in node.children[0].children
                for argument in (child.metadata["spread_items"] if child.type == ASTType.SPREAD_EXPRESSION else [child])
            ]
            for source_index, source_argument in enumerate(source_arguments):
                argument = (
                    source_argument.children[0] if source_argument.type == ASTType.NAMED_ARGUMENT else source_argument
                )
                argument_type = self._node_type(argument)
                parameter_index = source_indices[source_index]
                parameter_type = parameter_types[parameter_index]
                if (
                    isinstance(argument_type, JunctionType)
                    and not isinstance(parameter_type, JunctionType)
                    and parameter_type != BOOL
                ):
                    distributed.append((parameter_index, argument_type))
            if distributed:
                combinations = 1
                for _, argument_type in distributed:
                    combinations *= len(argument_type.members)
                result_type = JunctionType(
                    receiver_type.mode,
                    tuple(member for member in result_type.members for _ in range(combinations)),
                )
                node.children[0].metadata["junction_distributed_arguments"] = tuple(index for index, _ in distributed)
            node.metadata["junction_member_plan"] = plan
            self._record_type(node.children[0], result_type)
            return self._record_type(node, result_type) and node
        for member_plan in plan[2] if plan[0] == "junction" else ():
            if member_plan[0] == "junction":
                continue
            member_type = member_plan[1]
            class_type = member_type.base if isinstance(member_type, GenericType) else member_type
            if not isinstance(class_type, (ClassType, RecordType, ProtocolType, EntryType, JunctionType)):
                if (
                    member is not None
                    and member.type == ASTType.CALL_EXPRESSION
                    and isinstance(class_type, (ArrayType, CollectionType, MapType))
                ):
                    continue
                self._raise_error(
                    f"Junction member access is not supported for '{member_type}'",
                    node,
                    TypeMismatchError,
                )
        if node.children and node.children[0].type == ASTType.CALL_EXPRESSION and plan[0] == "junction":
            signatures = [
                tuple(member_plan[2].children[0].metadata.get("bound_argument_types", ())) for member_plan in plan[2]
            ]
            if signatures and any(signature != signatures[0] for signature in signatures[1:]):
                self._raise_error("Junction methods require compatible signatures", node, TypeMismatchError)
            defaults = []
            first_call = plan[2][0][2].children[0]
            source_indices = first_call.metadata.get("bound_argument_source_indices", ())
            first_names = first_call.metadata.get("bound_argument_names", ())
            first_omitted = [index for index in range(len(first_names)) if index not in source_indices]
            for member_plan in plan[2]:
                analyzed_call = member_plan[2].children[0]
                bound_arguments = analyzed_call.metadata.get("bound_arguments", ())
                member_indices = analyzed_call.metadata.get("bound_argument_source_indices", ())
                supplied = set(member_indices)
                names = analyzed_call.metadata.get("bound_argument_names", ())

                def uses_receiver(argument):
                    return (
                        argument.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS} and argument.value == "self"
                    ) or any(uses_receiver(child) for child in argument.children)

                omitted = [argument for index, argument in enumerate(bound_arguments) if index not in supplied]
                if any(uses_receiver(argument) for argument in omitted):
                    self._raise_error(
                        "Junction methods cannot use receiver-dependent defaults", node, TypeMismatchError
                    )
                if any(self._junction_default_references(argument, names) for argument in omitted):
                    self._raise_error(
                        "Junction methods cannot use parameter-dependent defaults", node, TypeMismatchError
                    )
                defaults.append(
                    tuple(
                        sorted(
                            (names[index], self._junction_default_shape(argument))
                            for index, argument in enumerate(bound_arguments)
                            if index not in supplied
                        )
                    )
                )
                if any(first_names[index] not in names for index in first_omitted):
                    self._raise_error("Junction methods require compatible parameter names", node, TypeMismatchError)
                argument_order = [0, *(index + 1 for index in member_indices)]
                argument_order.extend(names.index(first_names[index]) + 1 for index in first_omitted)
                analyzed_call.metadata["junction_method_argument_order"] = tuple(argument_order)
            if defaults and any(default != defaults[0] for default in defaults[1:]):
                self._raise_error(
                    "Junction methods require identical defaults for omitted arguments", node, TypeMismatchError
                )
            result_members = []
            distributed_indices = set()
            method_specializations = []
            for member_plan in plan[2]:
                analyzed_call = member_plan[2].children[0]
                type_arguments = tuple(analyzed_call.metadata.get("resolved_type_arguments", ()))
                if type_arguments:
                    method_specializations.append(
                        (
                            analyzed_call.metadata.get("receiver_class"),
                            str(node.children[0].value),
                            type_arguments,
                            analyzed_call.metadata.get("resolved_method_owner"),
                            analyzed_call.metadata.get("virtual_slot_root"),
                        )
                    )
                result = self._node_type(member_plan[2])
                combinations = [()]
                call_distributed_indices = []
                for index, (argument, parameter_type) in enumerate(
                    zip(
                        analyzed_call.metadata.get("bound_arguments", ()),
                        analyzed_call.metadata.get("bound_argument_types", ()),
                        strict=True,
                    )
                ):
                    argument_type = self._node_type(argument)
                    if (
                        isinstance(argument_type, JunctionType)
                        and not isinstance(parameter_type, JunctionType)
                        and parameter_type != BOOL
                    ):
                        members = (
                            argument_type.members if argument_type.mode == receiver_type.mode else (argument_type,)
                        )
                        combinations = [(*combo, member) for combo in combinations for member in members]
                        distributed_indices.add(index)
                        call_distributed_indices.append(index)
                if call_distributed_indices:
                    analyzed_call.metadata["junction_distributed_arguments"] = tuple(call_distributed_indices)
                result_members.extend(self._junction_nested_call_result(members, result) for members in combinations)
            result_type = JunctionType(receiver_type.mode, tuple(result_members))
            if method_specializations:
                node.children[0].metadata["junction_member_method_specializations"] = tuple(method_specializations)
            if distributed_indices:
                node.children[0].metadata["junction_distributed_arguments"] = tuple(sorted(distributed_indices))
        node.metadata["junction_member_plan"] = plan
        self._record_type(node, result_type)
        if node.children and node.children[0].type == ASTType.CALL_EXPRESSION:
            member_call = node.children[0]
            self._record_type(member_call, result_type)
            first_plan = plan[2][0] if plan[0] == "junction" and plan[2] else None
            if first_plan is not None and first_plan[0] == "member":
                analyzed_call = first_plan[2].children[0]
                member_call.metadata.update(analyzed_call.metadata)
                for source_argument, analyzed_argument in zip(
                    member_call.children, analyzed_call.children, strict=True
                ):
                    self._copy_analyzed_node(source_argument, analyzed_argument)
        return node

    def _copy_analyzed_node(self, node: ASTNode, analyzed: ASTNode) -> None:
        node.metadata.update(analyzed.metadata)
        self._record_type(node, self._node_type(analyzed))
        for child, analyzed_child in zip(node.children, analyzed.children, strict=False):
            self._copy_analyzed_node(child, analyzed_child)

    @staticmethod
    def _junction_default_shape(node: ASTNode):
        symbol = node.metadata.get("resolved_symbol")
        binding = node.metadata.get("codegen_name") or getattr(symbol, "codegen_name", None)
        return (
            node.type,
            node.value,
            binding,
            tuple(JunctionAnalyzerMixin._junction_default_shape(child) for child in node.children),
        )

    @staticmethod
    def _junction_default_references(
        node: ASTNode, parameter_names: tuple[str, ...], *, include_receiver: bool = False
    ) -> bool:
        return (
            node.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
            and (str(node.value) in parameter_names or (include_receiver and node.value == "self"))
        ) or any(
            JunctionAnalyzerMixin._junction_default_references(
                child, parameter_names, include_receiver=include_receiver
            )
            for child in node.children
        )

    def _visit_AssignmentExpression(self, node: ASTNode) -> ASTNode:
        target = node.children[0]
        temporary_receiver = target.metadata.get("junction_receiver_expression")
        if temporary_receiver is not None:
            receiver_value = self._safe_visit(temporary_receiver)
            receiver_type = self._node_type(receiver_value)
        else:
            receiver = (
                self.current_scope.lookup(str(target.value)) if target.type == ASTType.CLASS_MEMBER_ACCESS else None
            )
            receiver_type = getattr(receiver, "type", None)
        if target.type != ASTType.CLASS_MEMBER_ACCESS or not isinstance(receiver_type, JunctionType):
            return super()._visit_AssignmentExpression(node)
        if len(target.children) != 1 or target.children[0].type != ASTType.CLASS_MEMBER_ACCESS:
            self._raise_error("Junction field writes require field access", target, TypeMismatchError)
        field_path = []
        field_node = target.children[0]
        while True:
            field_path.append(str(field_node.value))
            if not field_node.children:
                break
            if len(field_node.children) != 1 or field_node.children[0].type != ASTType.CLASS_MEMBER_ACCESS:
                self._raise_error("Junction field writes require field access", field_node, TypeMismatchError)
            field_node = field_node.children[0]
        operator = node.token.value if node.token is not None else "="
        if operator == "**=":
            self._raise_error("Compound operator '**=' is not supported", node, TypeMismatchError)
        compound = operator != ":="

        right = self._safe_visit(node.children[1])
        right_type = self._node_type(right)
        if isinstance(right_type, JunctionType):
            self._raise_error("Junction-valued assignment is not supported", node, TypeMismatchError)

        plan, _ = self._analyze_junction_member_access(target, receiver_type)
        writes = []
        for member_type, member_plan in zip(receiver_type.members, plan[2], strict=True):
            field_type = self._junction_write_field_type(member_type, field_path, right_type, operator, node, target)
            writes.append((member_type, field_type, member_plan[2]))
        target.metadata["junction_member_plan"] = plan
        node.metadata["junction_member_write_plan"] = tuple(writes)
        node.metadata["junction_member_write_path"] = tuple(field_path)
        node.metadata["junction_member_write_operator"] = operator
        if compound:
            node.metadata["junction_member_write_result_owned"] = True
        self._record_type(target, JunctionType(receiver_type.mode, tuple(field_type for _, field_type, _ in writes)))
        result_type = (
            JunctionType(receiver_type.mode, tuple(field_type for _, field_type, _ in writes))
            if compound
            else right_type
        )
        if right_type == NONE and isinstance(self._expected_expression_type, OptionType):
            result_type = self._expected_expression_type
        elif (
            right_type == NONE
            and writes
            and isinstance(writes[0][1], OptionType)
            and all(field_type == writes[0][1] for _, field_type, _ in writes)
        ):
            result_type = writes[0][1]
        return self._record_type(node, result_type) and node

    def _junction_write_field_type(
        self,
        member_type: SemanticType,
        field_path: list[str],
        right_type: SemanticType,
        operator: str,
        node: ASTNode,
        target: ASTNode,
    ) -> SemanticType:
        if isinstance(member_type, JunctionType):
            return JunctionType(
                member_type.mode,
                tuple(
                    self._junction_write_field_type(child, field_path, right_type, operator, node, target)
                    for child in member_type.members
                ),
            )
        field_type = member_type
        for index, field_name in enumerate(field_path):
            class_type = field_type.base if isinstance(field_type, GenericType) else field_type
            if isinstance(class_type, ProtocolType):
                protocol = self.current_scope.lookup(class_type.name) or self._lookup_symbol_by_codegen_name(
                    class_type.name
                )
                if not isinstance(protocol, ProtocolSymbol):
                    self._raise_error(f"Type '{field_type}' has no mutable members", target, TypeMismatchError)
                attribute = protocol.attributes.get(field_name)
                if attribute is None:
                    self._raise_error(f"Unknown member '{field_name}' on '{protocol.name}'", target, TypeMismatchError)
                bindings = (
                    dict(zip(protocol.type_parameters, field_type.arguments, strict=True))
                    if isinstance(field_type, GenericType)
                    else {}
                )
                if isinstance(field_type, GenericType):
                    bindings.update(dict(field_type.associated_bindings))
                field_type = self._substitute_type(attribute.type, bindings)
                continue
            class_symbol = (
                self.current_scope.lookup(class_type.name) or self._lookup_symbol_by_codegen_name(class_type.name)
                if isinstance(class_type, ClassType)
                else None
            )
            if not isinstance(class_symbol, ClassSymbol):
                self._raise_error("Nested junction field writes require class fields", target, TypeMismatchError)
            attribute = self._find_attribute(class_symbol, field_name)
            if attribute is None:
                self._raise_error(f"Unknown member '{field_name}' on '{class_symbol.name}'", target, TypeMismatchError)
            if index == len(field_path) - 1 and not attribute.is_mutable:
                self._raise_error(f"Cannot assign to constant member '{field_name}'", target, TypeMismatchError)
            field_type = self._substitute_type(attribute.type, self._class_type_bindings(field_type, class_symbol))
        if operator != ":=":
            compound_type = field_type.inner if isinstance(field_type, OptionType) else field_type
            if compound_type not in {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64}:
                self._raise_error("Compound assignment requires numeric junction fields", node, TypeMismatchError)
            self._binary_result(operator[:-1], compound_type, right_type, node)
            if not self._is_assignable(compound_type, right_type, node):
                self._raise_error(f"Cannot assign {right_type} to {compound_type}", node, TypeMismatchError)
        elif not (right_type == NONE and isinstance(field_type, OptionType)) and not self._is_assignable(
            field_type, right_type, node
        ):
            self._raise_error(f"Cannot assign {right_type} to {field_type}", node, TypeMismatchError)
        return field_type

    def _analyze_junction_member_access(self, node: ASTNode, receiver_type: SemanticType):
        if isinstance(receiver_type, JunctionType):
            plans = []
            result_types = []
            for member_type in receiver_type.members:
                plan, result_type = self._analyze_junction_member_access(node, member_type)
                plans.append(plan)
                result_types.append(result_type)
            return ("junction", receiver_type.mode, tuple(plans)), JunctionType(receiver_type.mode, tuple(result_types))

        if node.children and node.children[0].type == ASTType.CALL_EXPRESSION:
            method = str(node.children[0].value)
            if (
                isinstance(receiver_type, CollectionType)
                and method == "append"
                or isinstance(receiver_type, (ArrayType, MapType))
                and method == "set"
            ):
                self._raise_error("Cannot mutate frozen collection members of a junction", node, TypeMismatchError)
        member_node = deepcopy(node)
        member_node.metadata["receiver_type"] = receiver_type
        previous_binding = getattr(self, "_junction_call_binding", False)
        self._junction_call_binding = True
        try:
            visited = super()._visit_ClassMemberAccess(member_node)
        finally:
            self._junction_call_binding = previous_binding
        return ("member", receiver_type, visited), self._node_type(visited)

    def _visit_CallExpression(self, node: ASTNode) -> ASTNode:
        receiver_expression = node.metadata.get("junction_callable_receiver_expression")
        if receiver_expression is not None:
            receiver = self.visit(receiver_expression)
            receiver_type = self._node_type(receiver)
            receiver_symbol = receiver.metadata.get("resolved_symbol")
            if receiver.metadata.get("type_arguments") and (
                isinstance(receiver_type, FunctionType)
                and isinstance(receiver_symbol, FunctionSymbol)
                or isinstance(receiver_symbol, ClassSymbol)
            ):
                node.value = receiver.value
                node.metadata.pop("junction_callable_receiver_expression")
                node.metadata["type_arguments"] = receiver.metadata["type_arguments"]
                node.metadata["resolved_symbol"] = receiver_symbol
                node.metadata["codegen_name"] = receiver.metadata.get("codegen_name") or receiver_symbol.codegen_name
                return self._visit_CallExpression(node)
            if not isinstance(receiver_type, JunctionType) or self._junction_callable_members(receiver_type) is None:
                self._raise_error("Indexed call requires a callable junction", node, TypeMismatchError)
            node.metadata["resolved_symbol"] = VariableSymbol(str(node.value), receiver_type)
        symbol = node.metadata.get("resolved_symbol") or self.current_scope.lookup(str(node.value))
        if isinstance(symbol, VariableSymbol) and isinstance(symbol.type, JunctionType):
            members = symbol.type.members
            callables = self._junction_callable_members(symbol.type)
            if callables:
                if node.metadata.get("type_arguments"):
                    self._raise_error("Callable junctions do not accept type arguments", node, TypeMismatchError)
                signature = callables[0]
                if any(
                    member.parameters != signature.parameters or member.returns != signature.returns
                    for member in callables[1:]
                ):
                    self._raise_error(
                        "Callable junction members require compatible signatures", node, TypeMismatchError
                    )
                if any(child.type == ASTType.NAMED_ARGUMENT for child in node.children) and any(
                    member.parameter_names != signature.parameter_names for member in callables[1:]
                ):
                    self._raise_error(
                        "Callable junction members require compatible parameter names", node, TypeMismatchError
                    )
                previous_binding = getattr(self, "_junction_call_binding", False)
                self._junction_call_binding = True
                try:
                    self._bind_call_arguments(node, signature)
                finally:
                    self._junction_call_binding = previous_binding
                names = node.metadata["bound_argument_names"]
                if any(
                    is_default
                    and (
                        index >= len(member.defaults)
                        or member.defaults[index] is None
                        or self._junction_default_shape(signature.defaults[index])
                        != self._junction_default_shape(member.defaults[index])
                    )
                    for member in callables[1:]
                    for index, is_default in enumerate(node.metadata["bound_argument_defaults"])
                ):
                    self._raise_error(
                        "Callable junction members require identical defaults for omitted arguments",
                        node,
                        TypeMismatchError,
                    )
                if any(
                    is_default and self._junction_default_references(argument, names)
                    for argument, is_default in zip(
                        node.metadata["bound_arguments"], node.metadata["bound_argument_defaults"], strict=True
                    )
                ):
                    self._raise_error(
                        "Callable junctions cannot use parameter-dependent defaults", node, TypeMismatchError
                    )
                distributed = [
                    (index, self._node_type(argument))
                    for index, argument in enumerate(node.metadata["bound_arguments"])
                    if isinstance(self._node_type(argument), JunctionType)
                    and not isinstance(signature.parameters[index], JunctionType)
                    and signature.parameters[index] != BOOL
                ]
                source_indices = tuple(node.metadata.get("bound_argument_source_indices", ()))
                distributed.sort(
                    key=lambda item: source_indices.index(item[0])
                    if item[0] in source_indices
                    else len(source_indices) + item[0]
                )
                combinations = [(member,) for member in members]
                for _, junction_type in distributed:
                    combinations = [(*combo, member) for combo in combinations for member in junction_type.members]
                node.metadata["junction_callable_receiver"] = True
                node.metadata["junction_callable_signature"] = signature
                node.metadata["junction_callable_distributed_arguments"] = tuple(index for index, _ in distributed)
                node.metadata["resolved_symbol"] = symbol
                return (
                    self._record_type(
                        node,
                        JunctionType(
                            symbol.type.mode,
                            tuple(
                                self._junction_nested_call_result(combo, signature.returns) for combo in combinations
                            ),
                        ),
                    )
                    and node
                )
            self._raise_error(f"'{node.value}' is not callable", node, TypeMismatchError)
        if (
            isinstance(symbol, FunctionSymbol)
            and symbol.is_builtin
            and node.value == "print"
            and len(node.children) == 1
            and node.children[0].type != ASTType.SPREAD_EXPRESSION
            and self._is_junction_expression(
                node.children[0].children[0] if node.children[0].type == ASTType.NAMED_ARGUMENT else node.children[0]
            )
        ):
            argument = (
                node.children[0].children[0] if node.children[0].type == ASTType.NAMED_ARGUMENT else node.children[0]
            )
            self._safe_visit(argument)
            argument_type = self._node_type(argument)
            self._validate_builtin_arguments(node, (argument,))  # type: ignore[attr-defined]
            if isinstance(argument_type, JunctionType) and not self._junction_printable(argument_type):
                self._raise_error(
                    f"print does not support junction member type in '{argument_type}'",
                    node,
                    TypeMismatchError,
                )
            self._record_type(node, NONE)
            node.metadata["is_builtin_call"] = True
            return node

        previous_binding = getattr(self, "_junction_call_binding", False)
        self._junction_call_binding = True
        try:
            visited = super()._visit_CallExpression(node)
        finally:
            self._junction_call_binding = previous_binding

        if isinstance(symbol, FunctionSymbol) and symbol.is_builtin and node.value == "print":
            arguments = node.metadata.get("builtin_spread_arguments", ())
            if not arguments and len(node.children) == 1 and node.children[0].type == ASTType.SPREAD_EXPRESSION:
                arguments = node.children
            if len(arguments) == 1:
                argument_type = self._node_type(arguments[0])  # type: ignore[attr-defined]
                if isinstance(argument_type, JunctionType) and not self._junction_printable(argument_type):
                    self._raise_error(  # type: ignore[attr-defined]
                        f"print does not support junction member type in '{argument_type}'", node, TypeMismatchError
                    )

        distributed = []
        bound_types = node.metadata.get("bound_argument_types", ())
        bound_arguments = node.metadata.get("bound_arguments", ())
        names = node.metadata.get("bound_argument_names", ())
        if not bound_types:
            return visited
        source_indices = node.metadata.get("bound_argument_source_indices", ())
        source_arguments = [
            argument
            for child in node.children
            for argument in (child.metadata["spread_items"] if child.type == ASTType.SPREAD_EXPRESSION else [child])
        ]
        for source_position, source_argument in enumerate(source_arguments):
            if source_position >= len(source_indices):
                continue
            parameter_index = source_indices[source_position]
            argument = (
                source_argument.children[0] if source_argument.type == ASTType.NAMED_ARGUMENT else source_argument
            )
            if parameter_index >= len(bound_types) or parameter_index >= len(bound_arguments):
                continue
            argument_type = self._node_type(argument)
            parameter_type = bound_types[parameter_index]
            if (
                isinstance(argument_type, JunctionType)
                and not isinstance(parameter_type, JunctionType)
                and parameter_type != BOOL
            ):
                distributed.append((parameter_index, argument_type))
        if distributed:
            defaults = node.metadata.get("bound_argument_defaults", ())
            for index, is_default in enumerate(defaults):
                if is_default and self._junction_default_references(bound_arguments[index], names):
                    self._raise_error(
                        "Distributed calls cannot use parameter-dependent defaults", node, TypeMismatchError
                    )
            result_type = self._node_type(visited)
            combinations = [()]
            for _, junction_type in distributed:
                combinations = [(*combo, member) for combo in combinations for member in junction_type.members]
            result_type = JunctionType(
                distributed[0][1].mode,
                tuple(self._junction_nested_call_result(members, result_type) for members in combinations),
            )
            self._record_type(visited, result_type)
            node.metadata["junction_distributed_arguments"] = tuple(index for index, _ in distributed)
            node.metadata["junction_argument_modes"] = tuple(
                (index, junction_type.mode) for index, junction_type in distributed
            )
            node.metadata["junction_result_mode"] = distributed[0][1].mode
        return visited

    @classmethod
    def _junction_nested_call_result(cls, members: tuple[SemanticType, ...], result_type: SemanticType) -> SemanticType:
        nested = [(index, member) for index, member in enumerate(members) if isinstance(member, JunctionType)]
        if not nested:
            return result_type
        combinations = [members]
        for index, junction in nested:
            combinations = [
                (*combo[:index], child, *combo[index + 1 :]) for combo in combinations for child in junction.members
            ]
        return JunctionType(
            nested[0][1].mode,
            tuple(cls._junction_nested_call_result(combo, result_type) for combo in combinations),
        )

    @classmethod
    def _junction_callable_members(cls, semantic_type: SemanticType) -> tuple[FunctionType, ...] | None:
        if isinstance(semantic_type, FunctionType):
            return (semantic_type,)
        if not isinstance(semantic_type, JunctionType):
            return None
        signatures = []
        for member in semantic_type.members:
            nested = cls._junction_callable_members(member)
            if nested is None:
                return None
            signatures.extend(nested)
        return tuple(signatures)

    @classmethod
    def _junction_printable(cls, semantic_type: SemanticType) -> bool:
        if isinstance(semantic_type, JunctionType):
            return all(cls._junction_printable(member) for member in semantic_type.members)
        if isinstance(semantic_type, TupleType):
            return not semantic_type.variadic and all(
                member != NONE and cls._junction_printable(member) for member in semantic_type.elements
            )
        return semantic_type in {NONE, BOOL, BYTE, CHAR, COMPLEX, FLOAT32, FLOAT64, INT8, INT32, INT64, STRING}

    def _visit_IfStatement(self, node: ASTNode) -> None:
        condition = self._safe_visit(node.value)
        condition_type = self._node_type(condition)
        if not isinstance(condition_type, UnknownType) and not (
            condition_type == BOOL or self._junction_contains_only_bools(condition_type)
        ):
            self._raise_error("If condition requires bool", node, TypeMismatchError, code="E0300")
        symbols = self._written_constant_symbols(node.children)  # type: ignore[attr-defined]
        before = [symbol.compile_time_integer for symbol in symbols]
        self._visit_scoped_children(node.children)
        literal = str(node.value.value).lower() if node.value.type == ASTType.BOOLEAN_LITERAL else None
        for symbol, original in zip(symbols, before, strict=True):
            if literal == "false":
                self._set_compile_time_integer(symbol, original)  # type: ignore[attr-defined]
            elif literal != "true" and symbol.compile_time_integer != original:
                self._set_compile_time_integer(symbol, None)  # type: ignore[attr-defined]

    _visit_ElseIfStatement = _visit_IfStatement

    def _visit_LoopStatement(self, node: ASTNode) -> None:
        if node.value is not None:
            condition = self._safe_visit(node.value)
            condition_type = self._node_type(condition)
            if not isinstance(condition_type, UnknownType) and not (
                condition_type == BOOL or self._junction_contains_only_bools(condition_type)
            ):
                self._raise_error("Loop condition requires bool", node, TypeMismatchError, code="E0300")
        return super()._visit_LoopStatement(node)

    def _visit_AssertStatement(self, node: ASTNode) -> None:
        condition = self._safe_visit(node.children[0])
        condition_type = self._node_type(condition)
        if not isinstance(condition_type, UnknownType) and not (
            condition_type == BOOL or self._junction_contains_only_bools(condition_type)
        ):
            self._raise_error(
                f"assert requires bool condition, got {condition_type}",
                node,
                TypeMismatchError,
                code="E0300",
            )

    def _visit_TernaryExpression(self, node: ASTNode) -> ASTNode:
        condition = self._visit_expecting(node.children[0], None)
        condition_type = self._node_type(condition)
        if not isinstance(condition_type, UnknownType) and not (
            condition_type == BOOL or self._junction_contains_only_bools(condition_type)
        ):
            self._raise_error("Ternary condition requires bool", node, TypeMismatchError, code="E0300")
        expected = getattr(self, "_junction_expression_contexts", {}).get(id(node)) or self._expected_expression_type
        previous_expected = self._expected_expression_type
        self._expected_expression_type = expected
        try:
            true_value, false_value = self._visit_ternary_branches(node, condition)  # type: ignore[attr-defined]
        finally:
            self._expected_expression_type = previous_expected
        true_type = self._node_type(true_value)
        false_type = self._node_type(false_value)
        result_type: SemanticType
        if isinstance(true_type, JunctionType) and isinstance(false_type, JunctionType):
            if true_type.mode != false_type.mode:
                self._raise_error("Ternary junction branches must use the same mode", node, TypeMismatchError)
            if isinstance(expected, JunctionType):
                if not self._is_assignable(expected, true_type, node) or not self._is_assignable(
                    expected, false_type, node
                ):
                    self._raise_error(
                        f"Ternary branch type is not allowed by expected junction type {expected}",
                        node,
                        TypeMismatchError,
                    )
                result_type = expected
            else:
                result_type = JunctionType(true_type.mode, (*true_type.members, *false_type.members))
        elif isinstance(true_type, JunctionType) or isinstance(false_type, JunctionType):
            self._raise_error(
                "Ternary branches must both be junctions or both be scalar values", node, TypeMismatchError
            )
        else:
            result_type = common_type(true_type, false_type)
        if result_type == NONE:
            self._raise_error("Ternary result cannot be none", node, TypeMismatchError)
        if isinstance(result_type, UnionType):
            self._raise_error("Union-valued ternaries require generic Union support", node, TypeMismatchError)
        for branch in node.children[1:]:
            self._convert_storage(branch, result_type)
        return self._record_type(node, result_type) and node

    @staticmethod
    def _junction_mode(value: object) -> str:
        return str(getattr(value, "name", value)).lower()

    @classmethod
    def _junction_contains_only_bools(cls, semantic_type: SemanticType) -> bool:
        if not isinstance(semantic_type, JunctionType):
            return False
        return all(
            cls._junction_contains_only_bools(member) if isinstance(member, JunctionType) else can_assign(BOOL, member)
            for member in semantic_type.members
        )
