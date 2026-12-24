"""Junction field writes through member assignment."""

from __future__ import annotations

from typing import Any

from src.analyzer.expressions.literal_operands import literal_chain
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import ClassSymbol, ProtocolSymbol, VariableSymbol
from src.analyzer.type_parts import holds_refinement
from src.analyzer.types import (
    BYTE,
    ClassType,
    FLOAT32,
    FLOAT64,
    GenericType,
    INT8,
    INT32,
    INT64,
    NONE,
    JunctionType,
    OptionType,
    ProtocolType,
    SemanticType,
)
from src.parser.schema import ASTNode, ASTType


class JunctionAssignmentAnalyzerMixin:
    def _visit_AssignmentExpression(self: Any, node: ASTNode) -> ASTNode:
        target = node.children[0]
        self._hold_field_receiver(target, node.children[1])
        temporary_receiver = target.metadata.get("junction_receiver_expression")
        if temporary_receiver is not None:
            receiver_value = self._safe_visit(temporary_receiver)
            receiver_type = self._node_type(receiver_value)
        else:
            receiver = (
                self.current_scope.lookup(str(target.value)) if target.type == ASTType.CLASS_MEMBER_ACCESS else None
            )
            receiver_type = getattr(receiver, "type", None)
            if isinstance(receiver, VariableSymbol) and isinstance(receiver_type, JunctionType):
                target.metadata["junction_receiver_symbol"] = receiver
        if target.type != ASTType.CLASS_MEMBER_ACCESS or not isinstance(receiver_type, JunctionType):
            if not self._expand_compound_assignment(node, receiver_type if temporary_receiver is not None else None):
                return super()._visit_AssignmentExpression(node)  # type: ignore[misc]
            previous = self.current_scope
            self._enter_scope()
            try:
                name = str(target.value)
                self.current_scope.define(name, VariableSymbol(name, receiver_type, is_initialized=True))
                return super()._visit_AssignmentExpression(node)  # type: ignore[misc]
            finally:
                self._leave_scope(previous)
        if len(target.children) != 1 or target.children[0].type != ASTType.CLASS_MEMBER_ACCESS:
            self._raise_error("Junction field writes require field access", target, TypeMismatchError, code="E0365")
        field_path = []
        field_node = target.children[0]
        while True:
            field_path.append(str(field_node.value))
            if not field_node.children:
                break
            if len(field_node.children) != 1 or field_node.children[0].type != ASTType.CLASS_MEMBER_ACCESS:
                self._raise_error(
                    "Junction field writes require field access", field_node, TypeMismatchError, code="E0365"
                )
            field_node = field_node.children[0]
        self._replaced_names.add(field_path[-1])
        operator = node.token.value if node.token is not None else "="
        compound = operator != ":="

        right = self._safe_visit(node.children[1])
        right_type = self._node_type(right) if compound else self._value_type(right)
        if isinstance(right_type, JunctionType):
            self._raise_error("Junction-valued assignment is not supported", node, TypeMismatchError, code="E0382")

        right_type = self._junction_operand_type(
            receiver_type, field_path, right, right_type, target, compound=compound
        )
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

    def _junction_operand_type(
        self: Any,
        receiver_type: JunctionType,
        field_path: list[str],
        right: ASTNode,
        right_type: SemanticType,
        target: ASTNode,
        *,
        compound: bool,
    ) -> SemanticType:
        """Give a written value the type of the field when every member's field has that one type."""
        if compound and literal_chain(right) is None:
            return right_type
        payloads = set()
        members = list(receiver_type.members)
        for member_type in members:
            if isinstance(member_type, JunctionType):
                members.extend(member_type.members)
                continue
            field_type = self._junction_field_type(member_type, field_path, target)
            payloads.add(field_type.inner if compound and isinstance(field_type, OptionType) else field_type)
        if len(payloads) == 1:
            (payload,) = payloads
            if not compound and holds_refinement(payload):
                return self._placed_type(right, payload)
            if compound and self._adopt_operand_type(right, payload):
                return payload
        return right_type

    def _junction_write_field_type(
        self: Any,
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
        field_type = self._junction_field_type(member_type, field_path, target)
        if operator != ":=":
            compound_type = field_type.inner if isinstance(field_type, OptionType) else field_type
            if compound_type not in {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64}:
                self._raise_error(
                    "Compound assignment requires numeric junction fields", node, TypeMismatchError, code="E0382"
                )
            self._binary_result(operator[:-1], compound_type, right_type, node)
            if not self._is_assignable(compound_type, right_type, node):
                self._raise_error(
                    f"Cannot assign {right_type} to {compound_type}", node, TypeMismatchError, code="E0300"
                )
        elif not (right_type == NONE and isinstance(field_type, OptionType)) and not self._is_assignable(
            field_type, right_type, node
        ):
            self._raise_error(f"Cannot assign {right_type} to {field_type}", node, TypeMismatchError, code="E0300")
        return field_type

    def _junction_field_type(
        self: Any, member_type: SemanticType, field_path: list[str], target: ASTNode
    ) -> SemanticType:
        """Resolve the type of the field ``field_path`` names on one junction member."""
        field_type = member_type
        for index, field_name in enumerate(field_path):
            class_type = field_type.base if isinstance(field_type, GenericType) else field_type
            if isinstance(class_type, ProtocolType):
                protocol = self.current_scope.lookup(class_type.name) or self._lookup_symbol_by_codegen_name(
                    class_type.name
                )
                if not isinstance(protocol, ProtocolSymbol):
                    self._raise_error(
                        f"Type '{field_type}' has no mutable members", target, TypeMismatchError, code="E0366"
                    )
                attribute = protocol.attributes.get(field_name)
                if attribute is None:
                    self._raise_error(
                        f"Unknown member '{field_name}' on '{protocol.name}'", target, TypeMismatchError, code="E0362"
                    )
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
                self._raise_error(
                    "Nested junction field writes require class fields", target, TypeMismatchError, code="E0382"
                )
            attribute = self._find_attribute(class_symbol, field_name)
            if attribute is None:
                self._raise_error(
                    f"Unknown member '{field_name}' on '{class_symbol.name}'",  # type: ignore[union-attr]
                    target,
                    TypeMismatchError,
                    code="E0362",
                )
            if index == len(field_path) - 1 and not attribute.is_mutable:
                self._raise_error(
                    f"Cannot assign to constant member '{field_name}'", target, TypeMismatchError, code="E0366"
                )
            field_type = self._member_type(class_symbol, field_type, field_name)
        return field_type
