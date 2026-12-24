"""Signatures of the methods of a matrix."""

from __future__ import annotations

from src.analyzer.types import INT64, NONE, STRING, CollectionType, FunctionType, MatrixType, SemanticType

# A matrix has no `len`: it could mean the first dimension, as in NumPy, or the number of elements.
MATRIX_LENGTH_HELP = "Use `m.size()` for the number of elements, or `m.shape()` for the dimensions"
INDICES = CollectionType("list", INT64)


def matrix_methods(receiver: MatrixType) -> dict[str, FunctionType]:
    element = receiver.element
    signatures: dict[str, tuple[dict[str, SemanticType], SemanticType]] = {
        "rank": ({}, INT64),
        "shape": ({}, INDICES),
        "size": ({}, INT64),
        "dtype": ({}, STRING),
        "get": ({"indices": INDICES}, element),
        "set": ({"indices": INDICES, "value": element}, NONE),
        "copy": ({}, receiver),
        "to_list": ({}, CollectionType("list", element)),
        "to_rows": ({}, CollectionType("list", CollectionType("list", element))),
    }
    return {
        name: FunctionType(f"matrix.{name}", tuple(parameters.values()), returns, parameter_names=tuple(parameters))
        for name, (parameters, returns) in signatures.items()
    }
