"""Semantic visitors for collection literals and ranges."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.conversions import only_written_lists, written_list
from src.analyzer.open_types import OpenType, common_type, common_types
from src.analyzer.types import (
    ArrayType,
    BYTE,
    CollectionType,
    GenericType,
    INT8,
    INT32,
    INT64,
    MapType,
    NONE,
    ProtocolType,
    RangeType,
    SemanticType,
    TupleType,
    UnionType,
    UnknownType,
    can_assign,
    entered_type,
)
from src.analyzer.schema import TypeMismatchError
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType


INTEGER_TYPES = {BYTE, INT8, INT32, INT64}


class CollectionAnalyzerMixin(AnalyzerBase):
    """Collection and range visitors mixed into the analyzer facade."""

    def _visit_SpreadExpression(self, node: ASTNode) -> ASTNode:
        if node.metadata.get("invalid_spread"):
            # Callers ask again for the items of a spread that they could not type.
            return node
        source = self._node_type(self._safe_visit(node.children[0]))
        if not isinstance(source, TupleType) or source.variadic:
            node.metadata["invalid_spread"] = True
            self._record_type(node, UnknownType())
            if not isinstance(source, UnknownType):
                self._raise_error("Call spread requires a fixed tuple", node, TypeMismatchError, code="E0300")
            return node
        self._record_type(node, source)
        return node

    def _element_types(self, node: ASTNode) -> tuple[SemanticType, ...]:
        expected = self._literal_place(node)  # type: ignore[attr-defined]
        if isinstance(expected, TupleType) and not expected.variadic and len(expected.elements) == len(node.children):
            kinds: tuple[SemanticType | None, ...] = expected.elements
        elif isinstance(expected, TupleType) and expected.variadic:
            kinds = expected.elements * len(node.children)
        else:
            element = expected.element if isinstance(expected, (CollectionType, ArrayType)) else None
            kinds = (element,) * len(node.children)
        return tuple(
            entered_type(self._node_type(self._visit_declared(child, kind)), kind)
            for child, kind in zip(node.children, kinds, strict=True)
        )

    def _visit_ListLiteral(self, node: ASTNode) -> ASTNode:
        elements: list[SemanticType] = []
        expected = self._literal_place(node)  # type: ignore[attr-defined]
        declared = expected if isinstance(expected, CollectionType) and expected.name.startswith("list[") else None
        for child in node.children:
            if child.type == ASTType.SPREAD_EXPRESSION:
                written = only_written_lists(child.children[0])
                source = self._spread_source(child, self._visit_declared(child.children[0], declared))  # type: ignore[attr-defined]
                if isinstance(source, UnionType) and written:
                    # Each arm is still to be built, so its elements join those of the list around it.
                    self._leave_union(child.children[0])  # type: ignore[attr-defined]
                    self._record_type(child, source)
                    elements.extend(member.element for member in source.members if isinstance(member, CollectionType))
                    continue
                if not isinstance(source, CollectionType) or not source.name.startswith("list["):
                    self._require_known(source)
                    self._raise_error(
                        "List spread requires a list source",
                        child,
                        TypeMismatchError,
                        code="E0300",
                        help="Spread `iter(values)` for its entries, or `values.keys()`"
                        if isinstance(source, MapType)
                        else None,
                    )
                    source = CollectionType("list", UnknownType())
                self._record_type(child, source)
                kind = source.element.wide or source.element
                elements.append(entered_type(kind, declared.element if declared is not None else None))
            else:
                element = declared.element if declared is not None else None
                elements.append(entered_type(self._node_type(self._visit_declared(child, element)), element))
        if not elements and declared is not None:
            self._type_empty_literal(node, declared)  # type: ignore[attr-defined]
            return node
        element_type = self._common_elements(tuple(elements), node)
        if declared is not None:
            element_type = self._declared_protocol_element(element_type, declared.element, node)
        for child in node.children:
            if child.type == ASTType.SPREAD_EXPRESSION:
                self._close_literal(child, CollectionType("list", element_type))  # type: ignore[attr-defined]
                spread_type = self._node_type(child)
                if (
                    isinstance(spread_type, CollectionType)
                    and spread_type.element != element_type
                    and not written_list(child.children[0])
                    and not can_assign(element_type, spread_type.element)
                ):
                    self._raise_error(
                        "List spread element type must match the result", child, TypeMismatchError, code="E0300"
                    )
        self._reject_complex_collection_element(element_type, node)
        self._record_type(node, CollectionType("list", element_type))
        self._convert_storage(node, CollectionType("list", element_type))
        return node

    def _visit_ArrayLiteral(self, node: ASTNode) -> ASTNode:
        elements = self._element_types(node)
        expected = self._literal_place(node)  # type: ignore[attr-defined]
        if not elements and isinstance(expected, ArrayType):
            self._type_empty_literal(node, expected)  # type: ignore[attr-defined]
            return node
        element_type = self._common_elements(elements, node)
        if isinstance(expected, ArrayType):
            element_type = self._declared_protocol_element(element_type, expected.element, node)
        self._reject_complex_collection_element(element_type, node)
        self._record_type(node, ArrayType(element_type, len(node.children)))
        self._convert_storage(node, ArrayType(element_type, len(node.children)))
        return node

    def _visit_SetLiteral(self, node: ASTNode) -> ASTNode:
        elements = self._element_types(node)
        expected = self._literal_place(node)  # type: ignore[attr-defined]
        if not elements and (
            isinstance(expected, MapType) or isinstance(expected, CollectionType) and expected.name.startswith("set[")
        ):
            self._type_empty_literal(node, expected)  # type: ignore[attr-defined]
            return node
        element_type = self._common_elements(elements, node)
        if isinstance(expected, CollectionType):
            element_type = self._declared_protocol_element(element_type, expected.element, node)
        self._reject_complex_collection_element(element_type, node)
        self._reject_handle_set_element(element_type, node)  # type: ignore[attr-defined]
        self._validate_hashable_key(element_type, node, use="Set element")
        self._record_type(node, CollectionType("set", element_type))
        self._convert_storage(node, CollectionType("set", element_type))
        return node

    def _visit_TupleLiteral(self, node: ASTNode) -> ASTNode:
        elements = []
        previous = self._expected_expression_type
        expected = self._literal_place(node)  # type: ignore[attr-defined]
        for index, child in enumerate(node.children):
            if isinstance(expected, TupleType):
                self._expected_expression_type = (
                    expected.elements[0]
                    if expected.variadic and expected.elements
                    else expected.elements[index]
                    if index < len(expected.elements)
                    else None
                )
            try:
                visited = self._safe_visit(child)
            finally:
                self._expected_expression_type = previous
            elements.append(self._node_type(visited))
            child.metadata["destructuring_integer"] = self._constant_integer(visited)  # type: ignore[attr-defined]
        self._record_type(node, TupleType(tuple(elements)))
        return node

    def _visit_MapEntry(self, node: ASTNode) -> ASTNode:
        for child in node.children:
            self._safe_visit(child)
        return node

    def _visit_MapLiteral(self, node: ASTNode) -> ASTNode:
        expected = self._literal_place(node)  # type: ignore[attr-defined]
        if not node.children and isinstance(expected, MapType):
            self._type_empty_literal(node, expected)  # type: ignore[attr-defined]
            return node
        keys: list[SemanticType] = []
        values: list[SemanticType] = []
        key, value = (expected.key, expected.value) if isinstance(expected, MapType) else (None, None)
        for entry in node.children:
            self._visit_declared(entry.children[0], key)
            self._visit_declared(entry.children[1], value)
            keys.append(entered_type(self._node_type(entry.children[0]), key))
            values.append(entered_type(self._node_type(entry.children[1]), value))
        key_type = self._common_elements(tuple(keys), node)
        value_type = self._common_elements(tuple(values), node)
        if isinstance(expected, MapType):
            value_type = self._declared_protocol_element(value_type, expected.value, node)
        self._reject_complex_collection_element(key_type, node)
        self._reject_complex_collection_element(value_type, node)
        self._validate_hashable_key(key_type, node)
        self._record_type(node, MapType(key_type, value_type))
        self._convert_storage(node, MapType(key_type, value_type))
        return node

    def _common_elements(
        self, elements: tuple[SemanticType, ...], node: ASTNode | None = None, *, declared: bool = False
    ) -> SemanticType:
        if not elements:
            if node is not None:
                node.metadata["fitting_members"] = self._written_members(node)  # type: ignore[attr-defined]
                self._empty_literals.append(node)
            return OpenType("empty collection requires context")
        if declared or node is None:
            return common_types(elements)
        expected = self._literal_place(node)  # type: ignore[attr-defined]
        if isinstance(expected, UnionType):
            # Several members are written this way, and the elements may tell which one it is.
            fitting = [
                member
                for member in self._written_members(node)  # type: ignore[attr-defined]
                if isinstance(member, (ArrayType, CollectionType))
                and all(can_assign(member.element, kind) for kind in elements)
            ]
            if len(fitting) == 1:
                return common_types(tuple(entered_type(kind, fitting[0].element) for kind in elements))
            if len(fitting) > 1 and NONE in elements:
                self._raise_error(
                    f"The literal fits {' and '.join(map(str, fitting))}, both in {expected}",
                    node,
                    TypeMismatchError,
                    code="E0300",
                    help="Give the literal a type of its own in a variable first",
                )
        result = common_types(elements)
        # A declared element type converts None into its own Option instead.
        if not isinstance(expected, (ArrayType, CollectionType, MapType)):
            self._reject_none_union_member(result, node)
        return result

    def _declared_protocol_element(
        self, element_type: SemanticType, declared: SemanticType, node: ASTNode
    ) -> SemanticType:
        """Type a literal of different classes by its declared protocol element type.

        Each class is checked against the protocol, since their union does not conform to it.
        """
        protocol = declared.base if isinstance(declared, GenericType) else declared
        if not isinstance(element_type, UnionType) or not isinstance(protocol, ProtocolType):
            return element_type
        for member in element_type.members:
            self._is_assignable(declared, member, node)  # type: ignore[attr-defined]
        return declared

    def _visit_RangeExpression(self, node: ASTNode) -> ASTNode:
        left = self._safe_visit(node.children[0])
        right = self._safe_visit(node.children[1])
        left_type = self._node_type(left)
        right_type = self._node_type(right)
        self._require_known(left_type)
        self._require_known(right_type)
        if left_type not in INTEGER_TYPES or right_type not in INTEGER_TYPES:
            self._raise_error("Range bounds must be integer types", node, TypeMismatchError, code="E0300")
        element_type = common_type(left_type, right_type)
        inclusive = node.value == TokenOperator.RANGE_INCLUSIVE
        self._record_type(node, RangeType(element_type, inclusive))
        return node


__all__ = ["CollectionAnalyzerMixin"]
