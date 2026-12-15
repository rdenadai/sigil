"""Semantic visitors for collection literals and ranges."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.types import (
    ArrayType,
    BYTE,
    CollectionType,
    INT8,
    INT32,
    INT64,
    MapType,
    OptionType,
    RangeType,
    SemanticType,
    TupleType,
    UnknownType,
    common_type,
)
from src.analyzer.schema import TypeMismatchError
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode


INTEGER_TYPES = {BYTE, INT8, INT32, INT64}


class CollectionAnalyzerMixin(AnalyzerBase):
    """Collection and range visitors mixed into the analyzer facade."""

    def _element_types(self, nodes: list[ASTNode]) -> tuple[SemanticType, ...]:
        expected = self._expected_expression_type
        while isinstance(expected, OptionType):
            expected = expected.inner
        if isinstance(expected, TupleType) and not expected.variadic and len(expected.elements) == len(nodes):
            kinds: tuple[SemanticType | None, ...] = expected.elements
        elif isinstance(expected, TupleType) and expected.variadic:
            kinds = expected.elements * len(nodes)
        else:
            element = expected.element if isinstance(expected, (CollectionType, ArrayType)) else None
            kinds = (element,) * len(nodes)
        return tuple(self._node_type(self._visit_declared(node, kind)) for node, kind in zip(nodes, kinds, strict=True))

    def _visit_ListLiteral(self, node: ASTNode) -> ASTNode:
        elements = self._element_types(node.children)
        if not elements and isinstance(self._expected_expression_type, CollectionType):
            if self._expected_expression_type.name == "list":
                self._record_type(node, self._expected_expression_type)
                return node
        element_type = self._common_elements(elements)
        self._reject_complex_collection_element(element_type, node)
        self._record_type(node, CollectionType("list", element_type))
        return node

    def _visit_ArrayLiteral(self, node: ASTNode) -> ASTNode:
        elements = self._element_types(node.children)
        if not elements and isinstance(self._expected_expression_type, ArrayType):
            self._record_type(node, self._expected_expression_type)
            return node
        element_type = self._common_elements(elements)
        self._reject_complex_collection_element(element_type, node)
        self._record_type(node, ArrayType(element_type, len(node.children)))
        return node

    def _visit_SetLiteral(self, node: ASTNode) -> ASTNode:
        elements = self._element_types(node.children)
        if not elements and isinstance(self._expected_expression_type, MapType):
            self._record_type(node, self._expected_expression_type)
            return node
        if not elements and isinstance(self._expected_expression_type, CollectionType):
            if self._expected_expression_type.name == "set":
                self._record_type(node, self._expected_expression_type)
                return node
        element_type = self._common_elements(elements)
        self._reject_complex_collection_element(element_type, node)
        self._record_type(node, CollectionType("set", element_type))
        return node

    def _visit_TupleLiteral(self, node: ASTNode) -> ASTNode:
        elements = self._element_types(node.children)
        self._record_type(node, TupleType(elements))
        return node

    def _visit_MapEntry(self, node: ASTNode) -> ASTNode:
        for child in node.children:
            self._safe_visit(child)
        return node

    def _visit_MapLiteral(self, node: ASTNode) -> ASTNode:
        if not node.children and isinstance(self._expected_expression_type, MapType):
            self._record_type(node, self._expected_expression_type)
            return node
        expected = self._expected_expression_type
        while isinstance(expected, OptionType):
            expected = expected.inner
        keys: list[SemanticType] = []
        values: list[SemanticType] = []
        for entry in node.children:
            self._visit_declared(entry.children[0], expected.key if isinstance(expected, MapType) else None)
            self._visit_declared(entry.children[1], expected.value if isinstance(expected, MapType) else None)
            keys.append(self._node_type(entry.children[0]))
            values.append(self._node_type(entry.children[1]))
        key_type = self._common_elements(tuple(keys))
        value_type = self._common_elements(tuple(values))
        self._reject_complex_collection_element(key_type, node)
        self._reject_complex_collection_element(value_type, node)
        self._validate_hashable_key(key_type, node)
        self._record_type(node, MapType(key_type, value_type))
        return node

    def _common_elements(self, elements: tuple[SemanticType, ...]) -> SemanticType:
        if not elements:
            return UnknownType("empty collection requires context")
        result = elements[0]
        for element in elements[1:]:
            result = common_type(result, element)
        return result

    def _visit_RangeExpression(self, node: ASTNode) -> ASTNode:
        left = self._safe_visit(node.children[0])
        right = self._safe_visit(node.children[1])
        left_type = self._node_type(left)
        right_type = self._node_type(right)
        if left_type not in INTEGER_TYPES or right_type not in INTEGER_TYPES:
            self._raise_error("Range bounds must be integer types", node, TypeMismatchError, code="E0300")
        element_type = common_type(left_type, right_type)
        inclusive = node.value == TokenOperator.RANGE_INCLUSIVE
        self._record_type(node, RangeType(element_type, inclusive))
        return node


__all__ = ["CollectionAnalyzerMixin"]
