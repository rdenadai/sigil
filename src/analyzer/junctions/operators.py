"""Distribute operators and indexing over junction operands."""

from __future__ import annotations

from itertools import product
from typing import Any

from src.analyzer.base import COLLECTION_LITERALS
from src.analyzer.comptime import merged_integer
from src.analyzer.expressions.comparisons import (
    MEMBERSHIP_OPERATORS,
    is_protocol_value,
    membership_targets,
    searched_element,
)
from src.analyzer.expressions.literal_operands import searched_literal_type
from src.analyzer.expressions.static_values import COMPILER_TYPES
from src.analyzer.open_literals import builds_result
from src.analyzer.renamed_names import mark_compared_code
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import (
    ClassSymbol,
    EnumSymbol,
    FunctionSymbol,
    ModuleSymbol,
    ProtocolSymbol,
    RecordSymbol,
    VariableSymbol,
)
from src.analyzer.type_parts import holds_refinement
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
    ClassType,
    FunctionType,
    GenericType,
    JunctionType,
    MatrixType,
    OptionType,
    ProtocolType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    UnionType,
    UnknownType,
    substitute_type,
)
from src.lexer.token import TokenKeyword, TokenOperator
from src.parser.schema import ASTNode, ASTType


def _takes_type(needle: ASTNode) -> bool:
    return needle.type in COLLECTION_LITERALS | {ASTType.TUPLE_LITERAL} or builds_result(needle)


def _has_place(operand: ASTNode) -> bool:
    """Tell whether an operand of `==` is written like a value that takes the type of its place."""
    return _takes_type(operand) or operand.type == ASTType.RECORD_LITERAL


class JunctionOperatorAnalyzerMixin:
    def _visit_BinaryExpression(self: Any, node: ASTNode) -> ASTNode:
        mark_compared_code(node)
        previous_expected = self._expected_expression_type
        operator = str(getattr(node.value, "value", node.value)).lower()
        membership, equality = operator in MEMBERSHIP_OPERATORS, operator in {"==", "!="}
        first = self._visit_right_first(node) if membership or equality and not _has_place(node.children[1]) else None
        if first is not None:
            kind = self._node_type(first)
            if membership:
                self._expected_expression_type = searched_element(kind)
            else:
                self._expected_expression_type = substitute_type(kind, TO_BASE)
        elif node.children[0].type == ASTType.MATRIX_LITERAL:
            self._expected_expression_type = None  # The other operand, or else the expected type, decides later.
        try:
            left = self._safe_visit(node.children[0])
        finally:
            self._expected_expression_type = previous_expected
        if (call := self._visit_operator_call(node, left)) is not None:
            return call
        left_type = self._node_type(left)
        left_integer = self._constant_integer(left)  # type: ignore[attr-defined]
        if isinstance(left_type, (MatrixType, ResultType)) and left.type != ASTType.MATRIX_LITERAL:
            self._expected_expression_type = left_type
        elif equality and _has_place(node.children[1]) and not _has_place(left):
            self._expected_expression_type = substitute_type(left_type, TO_BASE)
        elif membership and isinstance(left_type, (OptionType, UnionType)):
            self._expected_expression_type = searched_literal_type(node.children[1], left_type) or previous_expected
        logical = node.type == ASTType.LOGICAL_EXPRESSION
        symbols = self._written_constant_symbols([node.children[1]]) if logical else []  # type: ignore[attr-defined]
        before = [symbol.compile_time_integer for symbol in symbols]
        try:
            right = first or self._safe_visit(node.children[1])
        finally:
            self._expected_expression_type = previous_expected
        right_type = self._node_type(right)
        if membership:
            left_type = self._enter_element(left, left_type, right_type)
            right_type = self._enter_searched_literal(right, left_type)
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
                    elif literal is None:
                        value = merged_integer(symbol.compile_time_integer, original)
                        self._set_compile_time_integer(symbol, value)  # type: ignore[attr-defined]
        if isinstance(left_type, UnknownType) or isinstance(right_type, UnknownType):
            return self._record_type(node, UnknownType("junction operation operand")) and node

        operator = node.value.value if isinstance(node.value, (TokenOperator, TokenKeyword)) else str(node.value)
        operator = operator.lower()
        if isinstance(left_type, JunctionType) or isinstance(right_type, JunctionType):
            if not self._adapt_literals(right, left_type):
                self._adapt_literals(left, right_type)
            left_type, right_type = self._node_type(left), self._node_type(right)
        self._validate_literal_divisor(operator, right, node)  # type: ignore[attr-defined]
        result_type = self._distribute_binary_type(operator.lower(), left_type, right_type, node)
        if node.type == ASTType.LOGICAL_EXPRESSION:
            # Keep the parsed operands: a pipe analyzes its left side again as a call argument.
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

    def _visit_right_first(self: Any, node: ASTNode) -> ASTNode | None:
        """Visit the right side of `[1] in lists` or `[1] == held` first, unless it writes a variable.

        It gives the literal its type.
        """
        literal, other = node.children
        if not _has_place(literal) or self._written_constant_symbols([other]):
            return None
        return self._visit_expecting(other, None)

    def _enter_element(self: Any, needle: ASTNode, kind: SemanticType, container: SemanticType) -> SemanticType:
        """Convert what `in` looks for to the element type, as the argument of `contains`."""
        element = searched_element(container)
        if isinstance(container, JunctionType) and element is None and _takes_type(needle):
            if not all(membership_targets(kind, member) for member in container.members):
                self._raise_error(
                    f"The members of {container} have different element types, so the literal has no single type",
                    needle,
                    TypeMismatchError,
                    code="E0300",
                    help="Test each collection by itself",
                )
        if element is None or is_protocol_value(element) or isinstance(kind, (JunctionType, UnknownType)):
            return kind
        element = substitute_type(element, TO_BASE)
        if membership_targets(kind, container):
            return kind
        self._close_literal(needle, element)
        if not self._is_assignable(element, self._node_type(needle), needle):
            return kind
        self._convert_storage(needle, element)
        if isinstance(element, GenericType) and isinstance(element.base, ClassType):
            self._record_type(needle, element)  # An object of a subclass compares as one of the class.
        return self._node_type(needle)

    def _distribute_binary_type(
        self: Any, operator: str, left: SemanticType, right: SemanticType, node: ASTNode
    ) -> SemanticType:
        left_members = left.members if isinstance(left, JunctionType) else (left,)
        right_members = right.members if isinstance(right, JunctionType) else (right,)
        if isinstance(left, JunctionType):
            mode = left.mode
        elif isinstance(right, JunctionType):
            mode = right.mode
        else:
            return self._binary_result(operator, left, right, node)
        results = []
        calls = []
        for left_member, right_member in product(left_members, right_members):
            results.append(self._distribute_binary_type(operator, left_member, right_member, node))
            calls.append(node.metadata.pop("container_call", None))
        if any(calls):
            node.metadata["container_call"] = tuple(calls)  # The `contains` of each pair of members.
        return JunctionType(mode, tuple(results))

    def _visit_UnaryExpression(self: Any, node: ASTNode) -> ASTNode:
        operand_node = node.children[0]
        if node.value in {TokenOperator.INCREMENT, TokenOperator.DECREMENT}:
            self._hold_field_receiver(operand_node)
        if operand_node.type == ASTType.CLASS_MEMBER_ACCESS:
            operand = self._safe_visit(operand_node)
            if not isinstance(self._node_type(operand), JunctionType):
                return self._analyze_unary_operand(node, operand)
        else:
            if not self._is_junction_expression(operand_node):
                return super()._visit_UnaryExpression(node)  # type: ignore[misc]
            operand = self._safe_visit(operand_node)
        if node.value in {TokenOperator.INCREMENT, TokenOperator.DECREMENT}:
            symbol = self.current_scope.lookup(str(operand_node.value))
            if operand_node.type == ASTType.IDENTIFIER:
                if not isinstance(symbol, VariableSymbol) or not symbol.is_mutable:
                    self._raise_error(
                        "Postfix increment requires mutable junction identifier", node, TypeMismatchError, code="E0365"
                    )
            elif operand_node.type == ASTType.CLASS_MEMBER_ACCESS:
                if operand_node.metadata.get("module_member"):
                    module_symbol = operand_node.metadata.get("resolved_symbol")
                    if not isinstance(module_symbol, VariableSymbol) or not module_symbol.is_mutable:
                        self._raise_error(
                            "Postfix increment requires mutable module junction", node, TypeMismatchError, code="E0365"
                        )
                elif (
                    operand_node.metadata.get("junction_receiver_expression")
                    or len(operand_node.children) != 1
                    or operand_node.children[0].children
                ):
                    self._raise_error(
                        "Postfix increment requires direct mutable junction field",
                        node,
                        TypeMismatchError,
                        code="E0382",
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
                        self._raise_error(
                            "Postfix increment requires mutable junction field", node, TypeMismatchError, code="E0365"
                        )
                    self._replaced_names.add(field_name)
            else:
                self._raise_error(
                    "Postfix increment requires mutable junction target", node, TypeMismatchError, code="E0365"
                )
            kind = self._value_type(operand)
            if holds_refinement(kind):
                self._raise_error(f"Cannot assign {self._node_type(operand)} to {kind}", node, code="E0300")
            self._note_replaced(operand_node.metadata.get("resolved_symbol") or symbol)
        if (call := self._visit_negation_call(node, operand)) is not None:
            return call
        result_type = self._distribute_unary_type(node.value, self._node_type(operand), node)
        return self._record_type(node, result_type) and node

    def _visit_IndexExpression(self: Any, node: ASTNode) -> ASTNode:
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
                        "Generic type argument must name a type, not a value", argument, TypeMismatchError, code="E0372"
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
                self._raise_error(
                    "Generic type argument must name a type, not a value", argument, TypeMismatchError, code="E0372"
                )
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
        source_type = self._value_type(source)
        index_type = self._node_type(index)
        self._require_known(source_type)
        if not isinstance(source_type, JunctionType):
            self._raise_error(
                "Indexing is currently supported only for junctions", node, TypeMismatchError, code="E0381"
            )
        if index_type not in {BYTE, INT8, INT32, INT64}:
            self._raise_error("Junction index must be an integer", node, TypeMismatchError, code="E0300")
        return self._record_type(node, JunctionType(source_type.mode, source_type.members)) and node

    def _apply_class_argument(self: Any, node: ASTNode) -> None:
        """Read `Box[Item].make()` as a type argument when Box is a class or an enum; the parser cannot tell it from an index."""
        index = node.metadata.get("junction_receiver_expression")
        if index is None or index.type != ASTType.INDEX_EXPRESSION:
            return
        reference, raw_argument = index.children
        if reference.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            return
        symbol = self.current_scope.lookup(str(reference.value))
        owner = reference
        while isinstance(symbol, ModuleSymbol) and owner.children:
            owner = owner.children[0]
            symbol = symbol.members.get(str(owner.value))
        names_type = isinstance(symbol, (ClassSymbol, EnumSymbol, RecordSymbol)) or (
            symbol is None and reference.value in {"ptr", *COMPILER_TYPES}
        )
        argument = self._ambiguous_type_argument(raw_argument) if names_type and not owner.children else None
        if argument is None:
            return
        if self._has_value_type_argument(argument):
            self._raise_error(
                "Generic type argument must name a type, not a value", argument, TypeMismatchError, code="E0372"
            )
        owner.children = node.children
        owner.metadata["type_arguments"] = (argument,)
        node.value, node.token, node.children = reference.value, reference.token, reference.children
        node.metadata = reference.metadata

    def _has_value_type_argument(self: Any, node: ASTNode) -> bool:
        if node.type == ASTType.IDENTIFIER and self._lookup_type_parameter(str(node.value)) is None:
            if isinstance(self.current_scope.lookup(str(node.value)), VariableSymbol):
                return True
        return any(self._has_value_type_argument(child) for child in node.children)

    @classmethod
    def _ambiguous_type_argument(cls, node: ASTNode) -> ASTNode | None:
        if node.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            # `boxes.Item` parses as a member access; as a type it is one qualified name.
            names = [str(node.value)]
            last = node
            while last.children and last.children[0].type == ASTType.CLASS_MEMBER_ACCESS:
                last = last.children[0]
                names.append(str(last.value))
            if last.children or "junction_receiver_expression" in node.metadata:
                return None
            name = ".".join(names)
            arguments = last.metadata.get("type_arguments")
            if arguments:
                return ASTNode(type=ASTType.GENERIC_TYPE, value=name, children=list(arguments), token=node.token)
            return node if last is node else ASTNode(type=ASTType.IDENTIFIER, value=name, token=node.token)
        if node.type == ASTType.INDEX_EXPRESSION:
            base, argument = (cls._ambiguous_type_argument(child) for child in node.children)
            if base is not None and base.type == ASTType.IDENTIFIER and argument is not None:
                return ASTNode(type=ASTType.GENERIC_TYPE, value=base.value, children=[argument], token=base.token)
        return None

    def _is_junction_expression(self: Any, node: ASTNode) -> bool:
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

    def _field_chain_types(self: Any, node: ASTNode) -> list[SemanticType | None]:
        """Return the type of the first name in a chain of fields, then of each field; None ends the known part."""
        types = [getattr(self.current_scope.lookup(str(node.value)), "type", None)]
        member = node.children[0] if node.children else None
        while member is not None and types[-1] is not None:
            owner_type = types[-1]
            base = owner_type.base if isinstance(owner_type, GenericType) else owner_type
            owner = self.current_scope.lookup(base.name) if isinstance(base, (RecordType, ClassType)) else None
            field_type = None
            if isinstance(owner, ClassSymbol) and self._find_attribute(owner, str(member.value)) is not None:
                field_type = self._member_type(owner, owner_type, str(member.value))
            elif isinstance(owner, RecordSymbol) and (field := owner.fields.get(str(member.value))) is not None:
                arguments = owner_type.arguments if isinstance(owner_type, GenericType) else ()
                field_type = self._substitute_type(field.type, dict(zip(owner.type_parameters, arguments)))
            types.append(field_type)
            member = member.children[0] if member.children else None
        return types

    def _is_junction_node(self: Any, node: ASTNode) -> bool:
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
                source_type = self._field_chain_types(source)[-1]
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
            if isinstance(symbol, FunctionSymbol) and isinstance(symbol.type.returns, JunctionType):  # type: ignore[attr-defined]
                return True
        return False

    def _distribute_unary_type(self: Any, operator, operand_type: SemanticType, node: ASTNode) -> SemanticType:  # type: ignore[return]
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
                self._raise_error(
                    "Postfix increment requires numeric junction members", node, TypeMismatchError, code="E0382"
                )
            return operand_type
        if operator == TokenOperator.MINUS:
            if operand_type == BYTE or operand_type not in {INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}:
                self._raise_error("Unary '-' requires signed numeric operand", node, TypeMismatchError, code="E0300")
            return operand_type
        if operator == TokenOperator.TILDE:
            if operand_type not in {INT8, INT32, INT64}:
                self._raise_error("Unary '~' requires integer operand", node, TypeMismatchError, code="E0300")
            return operand_type
        self._raise_error(f"Unsupported unary operator '{operator}' on junction", node, TypeMismatchError, code="E0382")
