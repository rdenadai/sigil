"""The values that an evaluation gives back, and the literals that stand for them in the program."""

from __future__ import annotations

import math
import struct
from typing import Any

from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    STRING,
    ArrayType,
    SemanticType,
)
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType

# How the runtime stores each scalar, in the notation of `struct`.
FORMATS = {
    "bool": "?",
    "byte": "B",
    "int8": "b",
    "char": "I",
    "int32": "i",
    "int64": "q",
    "float32": "f",
    "float64": "d",
}
_SCALARS = {
    "bool": BOOL,
    "byte": BYTE,
    "int8": INT8,
    "char": CHAR,
    "int32": INT32,
    "int64": INT64,
    "float32": FLOAT32,
    "float64": FLOAT64,
    "string": STRING,
}
# The metadata of a `comptime` expression that has a value: its type and, for an integer, the number.
VALUE_TYPE = "comptime_type"
VALUE_INTEGER = "comptime_integer"
# That of one without a value: the error to report, which is None when another error explains it.
PROBLEM = "comptime_problem"
# A problem that the analysis of the program reports better when it finds it, too.
DOUBT = "comptime_doubt"
# The bytes of an array of scalars, in the literal that stands for it.
ARRAY_DATA = "comptime_data"

# A type as JSON data: the name of a scalar, or the element and the length of an array.
Shape = str | list


def shape_of(kind: object) -> Shape | None:
    """Describe a type whose values the compiler can embed, or return None for another type."""
    if isinstance(kind, ArrayType):
        element = shape_of(kind.element)
        return None if element is None else [element, kind.length]
    return next((name for name, scalar in _SCALARS.items() if kind == scalar), None)


def type_of(shape: Shape) -> SemanticType:
    return _SCALARS[shape] if isinstance(shape, str) else ArrayType(type_of(shape[0]), shape[1])


def literal(shape: Any, value: Any, token: Any) -> ASTNode:
    """Write a value as the literal that has it. The scalars of an array stay bytes, so a table costs little."""
    if isinstance(shape, list):
        if isinstance(shape[0], str) and shape[0] != "string":
            return ASTNode(ASTType.ARRAY_LITERAL, None, [], token, {ARRAY_DATA: bytes.fromhex(value)})
        return ASTNode(ASTType.ARRAY_LITERAL, None, [literal(shape[0], item, token) for item in value], token)
    if shape == "string":
        return ASTNode(ASTType.STRING_LITERAL, value.replace("\\", "\\\\"), token=token)
    number = struct.unpack(FORMATS[shape], bytes.fromhex(value))[0]
    if shape == "bool":
        return ASTNode(ASTType.BOOLEAN_LITERAL, "true" if number else "false", token=token)
    if shape == "byte":
        return ASTNode(ASTType.BYTE_LITERAL, f"\\x{number:02x}", token=token)
    if shape == "char":
        return ASTNode(ASTType.CHAR_LITERAL, f"\\u{{{number:x}}}", token=token)
    if shape in ("float32", "float64"):
        text = repr(number)
        if math.isnan(number):
            text = "-nan" if math.copysign(1, number) < 0 else "nan"
        return ASTNode(ASTType.FLOAT_LITERAL, text, token=token)
    digits = ASTNode(ASTType.INTEGER_LITERAL, str(abs(number)), token=token)
    return ASTNode(ASTType.UNARY_EXPRESSION, TokenOperator.MINUS, [digits], token) if number < 0 else digits


def set_value(node: ASTNode, shape: Any, value: Any) -> None:
    """Give a `comptime` expression its value: the literal replaces the operand."""
    node.metadata[VALUE_TYPE] = shape
    if shape in ("int8", "int32", "int64"):
        node.metadata[VALUE_INTEGER] = struct.unpack(FORMATS[shape], bytes.fromhex(value))[0]
    node.children = [literal(shape, value, node.token)]


def use_literals(analyses: dict[str, Any]) -> None:
    """Turn each `comptime` expression of an analyzed program into its literal, which code generation knows."""
    for analysis in analyses.values():
        for node in list(analysis.typed_nodes.values()):
            if node.type == ASTType.COMPTIME_EXPRESSION:
                found = node.children[0]
                node.type, node.value, node.children = found.type, found.value, found.children
                node.metadata |= found.metadata
