"""Types of `+`, `-`, `*` and `/` with a matrix, and shapes that are already known to be wrong."""

from __future__ import annotations

from typing import Any

from src.analyzer.expressions.literal_operands import literal_chain
from src.analyzer.matrix.elements import matrix_element_context
from src.analyzer.schema import TypeMismatchError
from src.analyzer.types import (
    BOOL,
    FLOAT32,
    FLOAT64,
    MATRIX_ELEMENTS,
    JunctionType,
    MatrixType,
    SemanticType,
    TypeParameterType,
)
from src.parser.schema import ASTNode, ASTType

# In the order of `operation` in src/runtime/matrix/elementwise.c.
MATRIX_OPERATIONS = ("+", "-", "*", "/")
_NUMBERS = {element for element in MATRIX_ELEMENTS if element != BOOL}
_SHAPE = "matrix_shape"


def matrix_quotient_element(element: SemanticType) -> SemanticType:
    """Return the element type of `/`: integers give `float64`."""
    return element if element in {FLOAT32, FLOAT64} else FLOAT64


def _known_shape(node: ASTNode) -> tuple[int, ...] | None:
    """Return the shape of a value that is written in place, or None when only the program knows it."""
    return tuple(node.value) if node.type == ASTType.MATRIX_LITERAL else node.metadata.get(_SHAPE)


def _broadcast(left: tuple[int, ...], right: tuple[int, ...]) -> tuple[int, ...] | None:
    """Return the shape that two shapes have together, or None when they do not fit."""
    rank = max(len(left), len(right))
    pairs = zip((1,) * (rank - len(left)) + left, (1,) * (rank - len(right)) + right, strict=True)
    result = tuple(one if other == 1 else other if one in {1, other} else -1 for one, other in pairs)
    return None if -1 in result else result


class MatrixOperatorAnalyzerMixin:
    """Give arithmetic with a matrix its type."""

    def _matrix_operation(
        self: Any, operator: str, left: SemanticType, right: SemanticType, node: ASTNode
    ) -> SemanticType:
        """Return the type of an operator with a matrix on at least one side."""
        if any(isinstance(self._node_type(child), JunctionType) for child in node.children):
            self._reject_matrix_operation(
                operator, left, right, node, "Compute each value before the junction holds it"
            )
        if operator not in MATRIX_OPERATIONS:
            self._reject_matrix_operation(
                operator, left, right, node, "The operators of a matrix are `+`, `-`, `*`, `/`, `==` and `!=`"
            )
        elements = self._matrix_operand_elements(left, right, node)
        for element in elements:
            if isinstance(element, TypeParameterType):
                help_text = f"{element} can be bool; use a matrix with a written element type"
                self._reject_matrix_operation(operator, left, right, node, help_text)
            if element not in _NUMBERS:
                help_text = (
                    "Arithmetic needs numbers: a matrix of them on one side, and a matrix or a number on the other"
                )
                self._reject_matrix_operation(operator, left, right, node, help_text)
        first, second = elements
        if first != second:
            self._reject_matrix_operation(
                operator,
                *(
                    MatrixType(kind) if isinstance(side, MatrixType) else kind
                    for kind, side in zip(elements, (left, right))
                ),
                node,
                "Both operands need the same element type; convert one of them explicitly",
            )
        self._check_known_shapes(node)
        return MatrixType(matrix_quotient_element(first) if operator == "/" else first)

    def _matrix_operand_elements(
        self: Any, left: SemanticType, right: SemanticType, node: ASTNode
    ) -> tuple[SemanticType, SemanticType]:
        """Return both element types after each literal took the type of the other operand."""
        kinds = [left, right]
        for index, child in enumerate(node.children):
            other = kinds[1 - index]
            if child.type == ASTType.MATRIX_LITERAL:
                expected = self._expected_expression_type if not isinstance(other, MatrixType) else other
                if matrix_element_context(expected) in _NUMBERS and kinds[index] != other:
                    self._retype_matrix_literal(child, expected)
                kinds[index] = self._node_type(child)
        for index, child in enumerate(node.children):
            other = kinds[1 - index]
            if isinstance(other, MatrixType) and other.element in _NUMBERS and literal_chain(child) is not None:
                self._convert_matrix_element(child, other.element)
                kinds[index] = other.element
        first, second = (kind.element if isinstance(kind, MatrixType) else kind for kind in kinds)
        return first, second

    def _reject_matrix_operation(
        self: Any, operator: str, left: SemanticType, right: SemanticType, node: ASTNode, help_text: str
    ) -> None:
        self._raise_error(
            f"Cannot perform operation '{operator}' between {left} and {right}",
            node,
            TypeMismatchError,
            code="E0300",
            help=help_text,
        )

    def _check_known_shapes(self: Any, node: ASTNode) -> None:
        """Report two shapes that are written in the source and can never fit."""
        left, right = (
            _known_shape(child) if isinstance(self._node_type(child), MatrixType) else () for child in node.children
        )
        if left is None or right is None:
            return
        shape = _broadcast(left, right)
        if shape is None:
            self._raise_error(
                f"The shapes {list(left)} and {list(right)} do not fit together",
                node,
                code="E0398",
                help="Lined up at the last dimension, two lengths must be equal, or one of them must be 1",
            )
        node.metadata[_SHAPE] = shape
