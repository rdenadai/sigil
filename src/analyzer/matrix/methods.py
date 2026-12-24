"""Signatures of the methods of a matrix.

The type of `to_array` and `to_nested` holds the lengths or the depth of the result, which only the program that asks
for them knows, so it comes from the expected type.
"""

from __future__ import annotations

from typing import Any

from src.analyzer.matrix.elements import matrix_quotient_element, split_nested
from src.analyzer.schema import TypeMismatchError
from src.analyzer.standard import MATRIX_ERROR
from src.analyzer.types import (
    BOOL,
    INT64,
    NONE,
    STRING,
    UNKNOWN,
    ArrayType,
    CollectionType,
    FunctionType,
    MatrixType,
    OptionType,
    ResultType,
    SemanticType,
    TypeParameterType,
    UnionType,
)
from src.parser.schema import ASTNode, ASTType

# A matrix has no `len`: it could mean the first dimension, as in NumPy, or the number of elements.
MATRIX_LENGTH_HELP = "Use `m.size()` for the number of elements, or `m.shape()` for the dimensions"
INDICES = CollectionType("list", INT64)
# In the order of `reduction` in src/runtime/matrix/reduce.c.
MATRIX_REDUCTIONS = ("sum", "prod", "min", "max", "mean", "argmin", "argmax", "all", "any")
_MASK_METHODS = {"all", "any"}
# These need elements that are numbers.
_NUMERIC = {"negate", "abs", "matmul", *MATRIX_REDUCTIONS} - _MASK_METHODS
TARGETED = {"to_array", "to_nested"}


def matrix_reduction_element(name: str, element: SemanticType) -> SemanticType:
    """Return the type of one result of a reduction."""
    if name in {"argmin", "argmax"}:
        return INT64
    return matrix_quotient_element(element) if name == "mean" else element


def matrix_methods(receiver: MatrixType) -> dict[str, FunctionType]:
    element = receiver.element
    flat = CollectionType("list", element)
    signatures: dict[str, tuple[dict[str, SemanticType], SemanticType]] = {
        "rank": ({}, INT64),
        "shape": ({}, INDICES),
        "size": ({}, INT64),
        "dtype": ({}, STRING),
        "get": ({"indices": INDICES}, element),
        "set": ({"indices": INDICES, "value": element}, NONE),
        "copy": ({}, receiver),
        "negate": ({}, receiver),
        "abs": ({}, receiver),
        "transpose": ({}, receiver),
        "matmul": ({"other": receiver}, receiver),
        **{name: ({}, matrix_reduction_element(name, element)) for name in MATRIX_REDUCTIONS},
        "to_list": ({}, ResultType(flat, MATRIX_ERROR)),
        "to_flat_list": ({}, ResultType(flat, MATRIX_ERROR)),
        "to_rows": ({}, ResultType(CollectionType("list", flat), MATRIX_ERROR)),
        "to_array": ({}, ResultType(UNKNOWN, MATRIX_ERROR)),
        "to_nested": ({}, ResultType(UNKNOWN, MATRIX_ERROR)),
    }
    return {
        name: FunctionType(f"matrix.{name}", tuple(parameters.values()), returns, parameter_names=tuple(parameters))
        for name, (parameters, returns) in signatures.items()
    }


def converts_to_expected(node: ASTNode) -> bool:
    """Tell whether a value is a conversion of a matrix that needs the type that its place expects."""
    while node.type in {ASTType.TRY_EXPRESSION, ASTType.NAMED_ARGUMENT, ASTType.CLASS_MEMBER_ACCESS}:
        if not node.children:
            return False
        node = node.children[0]
    return node.type == ASTType.CALL_EXPRESSION and node.value in TARGETED


def _target(expected: SemanticType | None, name: str) -> SemanticType | None:
    """Return the collection inside an expected type, when it names one."""
    while isinstance(expected, (OptionType, ResultType)):
        expected = expected.inner if isinstance(expected, OptionType) else expected.success
    kinds = expected.members if isinstance(expected, UnionType) else (expected,)
    found = [
        kind
        for kind in kinds
        if isinstance(kind, ArrayType) or name == "to_nested" and isinstance(kind, CollectionType)
    ]
    return found[0] if len(found) == 1 else None


class MatrixTargetAnalyzerMixin:
    def _matrix_signature(self: Any, member: ASTNode, receiver: MatrixType, signature: FunctionType) -> FunctionType:
        """Complete the signature of a method that depends on its arguments or its place."""
        name = str(member.value)
        self._check_matrix_method(member, receiver)
        if name in TARGETED:
            return self._matrix_target_signature(member, receiver)
        if name in MATRIX_REDUCTIONS and member.children:
            # An axis keeps its place with the length 1, so the result is a matrix.
            return FunctionType(signature.name, (INT64,), MatrixType(signature.returns), parameter_names=("axis",))
        return signature

    def _check_matrix_method(self: Any, member: ASTNode, receiver: MatrixType) -> None:
        """Reject arithmetic on a mask, and on an element type that can still turn out to be bool."""
        if member.value in _MASK_METHODS and receiver.element != BOOL:
            self._raise_error(
                f"matrix.{member.value} needs a mask, not {receiver}",
                member,
                TypeMismatchError,
                code="E0300",
                help="Only a Matrix[bool] has true and false elements",
            )
        if member.value in _NUMERIC and (receiver.element == BOOL or isinstance(receiver.element, TypeParameterType)):
            self._raise_error(
                f"matrix.{member.value} needs numbers, not {receiver}",
                member,
                TypeMismatchError,
                code="E0300",
                help="Use a matrix with a written numeric element type",
            )

    def _matrix_target_signature(self: Any, member: ASTNode, receiver: MatrixType) -> FunctionType:
        """Give `to_array` or `to_nested` the type that its place expects."""
        name = str(member.value)
        element = receiver.element
        shape = "array[{}, 3]" if name == "to_array" else "list[list[{}]]"
        example = f"`let values: {shape.format(element)} = try m.{name}()`"
        target = _target(self._expected_expression_type, name)
        if target is None:
            return self._raise_error(
                f"matrix.{name} needs an expected type",
                member,
                code="E0373",
                help=f"Declare the type of the result, as in {example}",
            )
        levels, leaf = split_nested(target)
        if name == "to_array" and not all(isinstance(level, ArrayType) for level in levels):
            self._raise_error(
                f"matrix.to_array gives arrays, not {target}",
                member,
                TypeMismatchError,
                code="E0307",
                help="Use `to_nested` for a type that has lists in it",
            )
        if not levels or leaf != element:
            self._raise_error(
                f"matrix.{name} gives values of type {element}, not {target}",
                member,
                TypeMismatchError,
                code="E0307",
                help=f"Declare the element type of the matrix, as in {example}",
            )
        returns = ResultType(target, MATRIX_ERROR)
        return FunctionType(f"matrix.{name}", (), returns, parameter_names=())
