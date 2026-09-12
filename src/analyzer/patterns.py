"""Semantic visitors for match patterns and arm-local narrowing."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.symbols import ClassSymbol, VariableSymbol
from src.analyzer.types import BOOL, ClassType, INT8, INT32, INT64, SemanticType, TupleType, UnknownType, common_type
from src.analyzer.schema import TypeMismatchError
from src.parser.schema import ASTNode, ASTType


class PatternAnalyzerMixin(AnalyzerBase):
    """Match statement/expression visitors mixed into the analyzer facade."""

    def _visit_MatchExpression(self, node: ASTNode) -> ASTNode:
        return self._analyze_match(node, expression=True)

    def _visit_MatchStatement(self, node: ASTNode) -> ASTNode:
        self._analyze_match(node, expression=False)
        return node

    def _analyze_match(self, node: ASTNode, *, expression: bool) -> ASTNode:
        subject = self._safe_visit(node.value)
        subject_type = self._node_type(subject)
        result_types: list[SemanticType] = []
        for arm in node.children:
            previous_scope = self.current_scope
            self._enter_scope()
            pattern = arm.children[0]
            self._analyze_pattern(pattern, subject_type)
            offset = 1
            if len(arm.children) == 3:
                guard = self._safe_visit(arm.children[1])
                if not isinstance(self._node_type(guard), UnknownType) and self._node_type(guard) != BOOL:
                    self._raise_error("Match guard requires bool", arm.children[1], TypeMismatchError)
                offset = 2
            result = self._safe_visit(arm.children[offset])
            result_types.append(self._node_type(result))
            self._leave_scope(previous_scope)
        if expression and result_types:
            result_type = result_types[0]
            for candidate in result_types[1:]:
                result_type = common_type(result_type, candidate)
            self._record_type(node, result_type)
        else:
            self._record_type(node, subject_type)
        return node

    def _analyze_pattern(self, pattern: ASTNode, subject_type: SemanticType) -> None:
        if pattern.type == ASTType.WILDCARD_PATTERN:
            return
        if pattern.type == ASTType.IDENTIFIER_PATTERN:
            self.current_scope.define(
                pattern.value,
                VariableSymbol(pattern.value, subject_type, is_mutable=False, is_initialized=True),
            )
            self._record_type(pattern, subject_type)
            return
        if pattern.type == ASTType.BINDING_PATTERN:
            self._analyze_pattern(pattern.children[0], subject_type)
            self.current_scope.define(
                pattern.value,
                VariableSymbol(pattern.value, subject_type, is_mutable=False, is_initialized=True),
            )
            self._record_type(pattern, subject_type)
            return
        if pattern.type == ASTType.OR_PATTERN:
            for alternative in pattern.children:
                self._analyze_pattern(alternative, subject_type)
            return
        if pattern.type == ASTType.TUPLE_PATTERN:
            if not isinstance(subject_type, TupleType) or len(subject_type.elements) != len(pattern.children):
                self._raise_error("Tuple pattern does not match subject tuple", pattern, TypeMismatchError)
            for child, child_type in zip(pattern.children, subject_type.elements, strict=True):
                self._analyze_pattern(child, child_type)
            return
        if pattern.type == ASTType.RANGE_PATTERN:
            if subject_type not in {INT8, INT32, INT64}:
                self._raise_error("Range pattern requires an integer subject", pattern, TypeMismatchError)
            return
        if pattern.type == ASTType.STRUCT_PATTERN:
            if not isinstance(subject_type, ClassType):
                self._raise_error("Struct pattern requires a class subject", pattern, TypeMismatchError)
            class_symbol = self.current_scope.lookup(subject_type.name)
            if not isinstance(class_symbol, ClassSymbol):
                self._raise_error(f"Unknown class '{subject_type.name}'", pattern)
            if pattern.value != subject_type.name:
                self._raise_error("Struct pattern type does not match subject", pattern, TypeMismatchError)
            for field in pattern.children:
                attribute = self._find_attribute(class_symbol, str(field.value))
                if attribute is None:
                    self._raise_error(f"Unknown member '{field.value}' on '{class_symbol.name}'", field)
                self._analyze_pattern(field.children[0], attribute.type)
            return
        literal = self._safe_visit(pattern)
        literal_type = self._node_type(literal)
        if literal_type != subject_type and subject_type not in {UnknownType()}:
            self._raise_error("Match pattern type does not match subject", pattern, TypeMismatchError)

    def _find_attribute(self, class_symbol: ClassSymbol, name: str):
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


__all__ = ["PatternAnalyzerMixin"]
