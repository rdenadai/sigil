"""Assignments, and the types that their targets take."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.conversions import COLLECTION_LITERALS
from src.analyzer.schema import TypeMismatchError
from src.analyzer.place_help import place_help
from src.analyzer.type_system.rows import is_row_type
from src.analyzer.symbols import ClassSymbol, ProtocolSymbol, RecordSymbol, VariableSymbol
from src.analyzer.types import (
    COMPLEX,
    INT8,
    INT32,
    INT64,
    GenericType,
    ClassType,
    MatrixType,
    OptionType,
    ProtocolType,
    RecordType,
    SemanticType,
    TypeParameterType,
    UnknownType,
)
from src.parser.schema import ASTNode, ASTType


class AssignmentAnalyzerMixin(AnalyzerBase):
    """Checks what `=`, `:=`, and the compound operators write."""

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
            self._raise_undefined(left)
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


__all__ = ["AssignmentAnalyzerMixin"]
