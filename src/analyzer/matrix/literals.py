"""Types of matrix literals: ``m![[1, 2], [3, 4]]``."""

from __future__ import annotations

from typing import Any

from src.analyzer.base import INSTANCE_MARK
from src.analyzer.conversions import arms_of
from src.analyzer.expressions.literal_operands import is_literal_operand
from src.analyzer.matrix.elements import matrix_element_context, matrix_element_problem, unsafe_matrix_element
from src.analyzer.open_types import OpenType
from src.analyzer.schema import TypeMismatchError
from src.analyzer.types import (
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    MatrixType,
    SemanticType,
    TypeParameterType,
    UnknownType,
)
from src.analyzer.unary_ternary import signed_integer_literal
from src.parser.schema import ASTNode, ASTType

# The largest magnitude below which a float type holds every integer.
_EXACT_INTEGERS: dict[SemanticType, int] = {FLOAT32: 1 << 24, FLOAT64: 1 << 53}


def _holds_exactly(number: int, kind: SemanticType) -> bool:
    """Tell whether a float type holds an integer: its significant bits must fit."""
    magnitude = abs(number)
    return magnitude == 0 or magnitude // (magnitude & -magnitude) < _EXACT_INTEGERS[kind]


class MatrixLiteralAnalyzerMixin:
    """Give a matrix literal its element type and convert the elements into it."""

    def _visit_MatrixLiteral(self: Any, node: ASTNode) -> ASTNode:
        element = self._known_matrix_element(self._expected_expression_type)
        if element is not None and (problem := matrix_element_problem(element)):
            self._raise_error(problem, node, TypeMismatchError, code="E0372")
        for child in node.children:
            self._visit_declared(child, element or FLOAT64)
        if element is None:
            # What is around the literal may still name another element type; see _retype_matrix_literal.
            node.metadata["written_types"] = [self._node_type(child) for child in node.children]
        self._type_matrix_literal(node, element or FLOAT64)
        return node

    def _known_matrix_element(self: Any, expected: SemanticType | None) -> SemanticType | None:
        """Return the element type that an expected type decides; a call may still have to infer it."""
        element = matrix_element_context(expected)
        pending = isinstance(element, TypeParameterType) and INSTANCE_MARK in element.name
        return None if pending or isinstance(element, OpenType) else element

    def _retype_matrix_literal(self: Any, node: ASTNode, target: SemanticType) -> None:
        """Give a literal that was visited without a type the one that its use turns out to need."""
        element = matrix_element_context(target)
        written = node.metadata.get("written_types")
        current = self._node_type(node)
        if (
            written is None
            or element is None
            or isinstance(element, (UnknownType, TypeParameterType))
            or not isinstance(current, MatrixType)
            or current.element == element
        ):
            return
        for child, kind in zip(node.children, written, strict=True):
            if child.metadata.get("implicit_conversion"):
                self._restore_converted_operand(child)
            self._record_type(child, kind)
        self._type_matrix_literal(node, element)

    def _type_matrix_literal(self: Any, node: ASTNode, element: SemanticType) -> None:
        for child in node.children:
            self._convert_matrix_element(child, element)
        self._record_type(node, MatrixType(element))

    def _convert_matrix_element(self: Any, child: ASTNode, element: SemanticType) -> None:
        if (arms := arms_of(child)) and is_literal_operand(child):
            # The exactness rule for integer literals must hold for each possible scalar.
            for arm in arms:
                self._convert_matrix_element(arm, element)
            self._record_type(child, element)
            return
        number = signed_integer_literal(child)
        if number is not None and element in _EXACT_INTEGERS and not _holds_exactly(number, element):
            self._raise_error(
                f"{element} cannot hold {number} exactly",
                child,
                code="E0380",
                help="Choose a wider element type, or write the rounded value as a float",
            )
        self._adopt_operand_type(child, element)
        if element in {INT8, INT32, INT64} and self._node_type(child) in {INT8, INT32, INT64}:
            # A constant expression that fits is converted here; the check of a declaration does the same.
            self._validate_literal_range(element, child, child)
            self._fold_integer(child, element)
        self._check_matrix_element(child, element)
        self._convert_storage(child, element, element=True)

    def _check_matrix_value(self: Any, call: ASTNode, position: int, name: str, element: SemanticType) -> None:
        """Hold the argument that becomes an element of a matrix to the rule of the literal."""
        for index, child in enumerate(call.children):
            named = child.type == ASTType.NAMED_ARGUMENT
            if child.value == name if named else index == position:
                value = child.children[0] if named else child
                if signed_integer_literal(value) is None and not isinstance(element, TypeParameterType):
                    self._check_matrix_element(value, element)

    def _check_matrix_element(self: Any, child: ASTNode, element: SemanticType) -> None:
        """Reject a value that the element type cannot always hold."""
        source = self._node_type(child)
        if isinstance(source, UnknownType):
            return
        help_text = unsafe_matrix_element(element, source)
        if help_text is not None:
            self._raise_error(
                f"Cannot use {source} as an element of {MatrixType(element)}",
                child,
                TypeMismatchError,
                code="E0300",
                help=help_text,
            )
