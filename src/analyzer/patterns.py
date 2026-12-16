"""Semantic visitors for match patterns and arm-local narrowing."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.symbols import ClassSymbol, VariableSymbol
from src.analyzer.types import (
    BOOL,
    ClassType,
    INT8,
    INT32,
    INT64,
    ResultType,
    SemanticType,
    TupleType,
    UnknownType,
    common_type,
)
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
        subject = self._visit_expecting(node.value, None)
        subject_type = self._node_type(subject)
        result_types: list[SemanticType] = []
        previous_irrefutable = False
        for arm in node.children:
            previous_scope = self.current_scope
            self._enter_scope()
            pattern = arm.children[0]
            if previous_irrefutable:
                self._raise_error("Match arm is unreachable after an irrefutable pattern", pattern)
            bindings = self._analyze_pattern(pattern, subject_type)
            for name, binding_type in bindings.items():
                self.current_scope.define(
                    name,
                    VariableSymbol(name, binding_type, is_mutable=False, is_initialized=True),
                )
            offset = 1
            if len(arm.children) == 3:
                guard = self._visit_expecting(arm.children[1], None)
                if not isinstance(self._node_type(guard), UnknownType) and self._node_type(guard) != BOOL:
                    self._raise_error("Match guard requires bool", arm.children[1], TypeMismatchError, code="E0300")
                offset = 2
            result = self._safe_visit(arm.children[offset])
            result_types.append(self._node_type(result))
            self._leave_scope(previous_scope)
            previous_irrefutable = len(arm.children) == 2 and self._is_irrefutable_pattern(pattern)
        if expression and result_types:
            result_type = result_types[0]
            for candidate in result_types[1:]:
                result_type = common_type(result_type, candidate)
            self._record_type(node, result_type)
        else:
            self._record_type(node, subject_type)
        return node

    def _analyze_pattern(self, pattern: ASTNode, subject_type: SemanticType) -> dict[str, SemanticType]:
        if pattern.type == ASTType.RESULT_PATTERN:
            if not isinstance(subject_type, ResultType):
                self._raise_error("Result pattern requires a Result value", pattern, TypeMismatchError, code="E0300")
                return {}
            payload_type = subject_type.success if pattern.value == "Ok" else subject_type.error
            self._record_type(pattern, subject_type)
            return self._analyze_pattern(pattern.children[0], payload_type)
        if pattern.type == ASTType.WILDCARD_PATTERN:
            return {}
        if pattern.type == ASTType.IDENTIFIER_PATTERN:
            self._record_type(pattern, subject_type)
            return {str(pattern.value): subject_type}
        if pattern.type == ASTType.BINDING_PATTERN:
            bindings = self._analyze_pattern(pattern.children[0], subject_type)
            self._add_pattern_binding(bindings, str(pattern.value), subject_type, pattern)
            self._record_type(pattern, subject_type)
            return bindings
        if pattern.type == ASTType.OR_PATTERN:
            alternatives: list[dict[str, SemanticType]] = []
            for alternative in pattern.children:
                alternatives.append(self._analyze_pattern(alternative, subject_type))
            first = alternatives[0]
            if any(candidate != first for candidate in alternatives[1:]):
                self._raise_error("OR pattern alternatives must define the same bindings", pattern)
            return first
        if pattern.type == ASTType.TUPLE_PATTERN:
            if not isinstance(subject_type, TupleType) or len(subject_type.elements) != len(pattern.children):
                self._raise_error(
                    "Tuple pattern does not match subject tuple", pattern, TypeMismatchError, code="E0300"
                )
                return {}
            tuple_bindings: dict[str, SemanticType] = {}
            for child, child_type in zip(pattern.children, subject_type.elements, strict=True):
                self._merge_pattern_bindings(tuple_bindings, self._analyze_pattern(child, child_type), child)
            return tuple_bindings
        if pattern.type == ASTType.RANGE_PATTERN:
            if subject_type not in {INT8, INT32, INT64}:
                self._raise_error("Range pattern requires an integer subject", pattern, TypeMismatchError, code="E0300")
            left, right = pattern.children
            left_type = self._node_type(self._safe_visit(left))
            right_type = self._node_type(self._safe_visit(right))
            if left_type != subject_type or right_type != subject_type:
                self._raise_error(
                    "Match range endpoints must match the integer subject type",
                    pattern,
                    TypeMismatchError,
                    code="E0300",
                )
            left_value = self._pattern_integer_value(left)
            right_value = self._pattern_integer_value(right)
            if left_value is None or right_value is None:
                self._raise_error("Match range endpoints must be integer constants", pattern, TypeMismatchError)
                return {}
            if left_value > right_value:
                self._raise_error("Match range start must not exceed its end", pattern, TypeMismatchError)
            return {}
        if pattern.type == ASTType.STRUCT_PATTERN:
            if not isinstance(subject_type, ClassType):
                self._raise_error("Struct pattern requires a class subject", pattern, TypeMismatchError, code="E0300")
            class_symbol = self.current_scope.lookup(subject_type.name)
            if not isinstance(class_symbol, ClassSymbol):
                self._raise_error(f"Unknown class '{subject_type.name}'", pattern)
                return {}
            if pattern.value != subject_type.name:
                self._raise_error(
                    "Struct pattern type does not match subject", pattern, TypeMismatchError, code="E0300"
                )
            struct_bindings: dict[str, SemanticType] = {}
            fields: set[str] = set()
            for field in pattern.children:
                field_name = str(field.value)
                if field_name in fields:
                    self._raise_error(f"Struct field '{field_name}' appears more than once", field)
                fields.add(field_name)
                attribute = self._find_attribute(class_symbol, field_name)
                if attribute is None:
                    self._raise_error(f"Unknown member '{field.value}' on '{class_symbol.name}'", field)
                    return {}
                self._merge_pattern_bindings(
                    struct_bindings,
                    self._analyze_pattern(field.children[0], attribute.type),
                    field,
                )
            return struct_bindings
        literal = self._safe_visit(pattern)
        literal_type = self._node_type(literal)
        if literal_type != subject_type and subject_type not in {UnknownType()}:
            self._raise_error("Match pattern type does not match subject", pattern, TypeMismatchError, code="E0300")
        return {}

    def _add_pattern_binding(
        self,
        bindings: dict[str, SemanticType],
        name: str,
        binding_type: SemanticType,
        node: ASTNode,
    ) -> None:
        if name in bindings:
            self._raise_error(f"Pattern name '{name}' is bound more than once", node)
        bindings[name] = binding_type

    def _merge_pattern_bindings(
        self,
        target: dict[str, SemanticType],
        source: dict[str, SemanticType],
        node: ASTNode,
    ) -> None:
        for name, binding_type in source.items():
            self._add_pattern_binding(target, name, binding_type, node)

    def _pattern_integer_value(self, pattern: ASTNode) -> int | None:
        if pattern.type != ASTType.INTEGER_LITERAL:
            return None
        try:
            return int(str(pattern.value).replace("_", ""), 0)
        except ValueError:
            return None

    def _is_irrefutable_pattern(self, pattern: ASTNode) -> bool:
        if pattern.type in {ASTType.WILDCARD_PATTERN, ASTType.IDENTIFIER_PATTERN}:
            return True
        if pattern.type == ASTType.BINDING_PATTERN:
            return self._is_irrefutable_pattern(pattern.children[0])
        if pattern.type == ASTType.TUPLE_PATTERN:
            return all(self._is_irrefutable_pattern(child) for child in pattern.children)
        if pattern.type == ASTType.OR_PATTERN:
            return all(self._is_irrefutable_pattern(child) for child in pattern.children)
        return False

    def _find_attribute(self, class_symbol: ClassSymbol, name: str):
        attribute = class_symbol.attributes.get(name)
        if attribute is not None:
            return attribute
        for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
            base = class_symbol.base_symbols.get(base_name) or self.current_scope.lookup(base_name)
            if isinstance(base, ClassSymbol):
                attribute = self._find_attribute(base, name)
                if attribute is not None:
                    return attribute
        return None


__all__ = ["PatternAnalyzerMixin"]
