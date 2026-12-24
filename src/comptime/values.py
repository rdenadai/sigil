"""The values that an evaluation gives back, and the literals that stand for them in the program."""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from typing import Any

from src.comptime.shapes import Shape, key_of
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
# The metadata of a `comptime` expression that has a value: its shape and, for an integer, the number.
VALUE_TYPE = "comptime_type"
VALUE_INTEGER = "comptime_integer"
# The whole value, as a `Value`.
VALUE = "comptime_value"
# That of one without a value: the error to report, which is None when another error explains it.
PROBLEM = "comptime_problem"
# A problem that the analysis of the program reports better when it finds it, too.
DOUBT = "comptime_doubt"
# The bytes of a collection of scalars, in the literal that stands for it. A map has those of its keys and its values.
ARRAY_DATA = "comptime_data"
# The shape of a node that stands for a value.
SHAPE = "comptime_shape"

_COLLECTIONS = {
    "array": ASTType.ARRAY_LITERAL,
    "list": ASTType.LIST_LITERAL,
    "set": ASTType.SET_LITERAL,
    "values": ASTType.TUPLE_LITERAL,
}


@dataclass(slots=True)
class Value:
    """A value as JSON, with its type. `fields` describes the records and the enums in the type."""

    shape: Shape
    value: Any
    fields: dict[str, list] = field(default_factory=dict)


def is_scalar(shape: Any) -> bool:
    return isinstance(shape, str) and shape != "string"


def literal(value: Value, token: Any) -> ASTNode:
    """Write a value as the literal that has it. The scalars of a collection stay bytes, so a table costs little."""
    return _literal(value.shape, value.value, value.fields, token)


def _literal(shape: Any, value: Any, fields: dict[str, list], token: Any) -> ASTNode:
    node = _scalar_literal(shape, value, token) if isinstance(shape, str) else _build(shape, value, fields, token)
    node.metadata[SHAPE] = shape
    return node


def _build(shape: list, value: Any, fields: dict[str, list], token: Any) -> ASTNode:
    def written(names: list, values: list) -> list[ASTNode]:
        return [
            ASTNode(ASTType.NAMED_ARGUMENT, name, [_literal(part, item, fields, token)], token)
            for (name, part), item in zip(names, values, strict=True)
        ]

    what, *parts = shape
    if what in _COLLECTIONS:
        if is_scalar(parts[0]):
            return ASTNode(_COLLECTIONS[what], None, [], token, {ARRAY_DATA: bytes.fromhex(value)})
        return ASTNode(_COLLECTIONS[what], None, [_literal(parts[0], item, fields, token) for item in value], token)
    if what == "map":
        if is_scalar(parts[0]) and is_scalar(parts[1]):
            return ASTNode(ASTType.MAP_LITERAL, None, [], token, {ARRAY_DATA: tuple(map(bytes.fromhex, value))})
        entries = []
        for pair in zip(*map(_items, parts, value), strict=True):
            children = [_literal(part, item, fields, token) for part, item in zip(parts, pair, strict=True)]
            entries.append(ASTNode(ASTType.MAP_ENTRY, None, children, token))
        return ASTNode(ASTType.MAP_LITERAL, None, entries, token)
    if what == "tuple":
        items = [_literal(part, item, fields, token) for part, item in zip(parts, value, strict=True)]
        return ASTNode(ASTType.TUPLE_LITERAL, None, items, token)
    if what == "option":
        if value is None:
            return ASTNode(ASTType.NONE_LITERAL, None, [], token)
        inner = _literal(parts[0], value[0], fields, token)
        return ASTNode(ASTType.CAST_EXPRESSION, None, [inner], token, {"implicit_conversion": True})
    described = fields[key_of(shape)]
    if what == "record":
        return ASTNode(ASTType.RECORD_LITERAL, shape[1], written(described, value), token)
    name, names = described[value[0]]
    # Only the qualified name tells the code generation that this is a variant.
    return ASTNode(ASTType.RECORD_LITERAL, f"{shape[1]}.{name}", written(names, value[1:]), token)


def _items(shape: Any, value: Any) -> list:
    """The elements of a collection, which are one text of hexadecimal digits for scalars."""
    if not is_scalar(shape):
        return value
    size = 2 * struct.calcsize(FORMATS[shape])
    return [value[start : start + size] for start in range(0, len(value), size)]


def _scalar_literal(shape: str, value: Any, token: Any) -> ASTNode:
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
    digits = ASTNode(ASTType.INTEGER_LITERAL, str(abs(number)), token=token, metadata={SHAPE: shape})
    return ASTNode(ASTType.UNARY_EXPRESSION, TokenOperator.MINUS, [digits], token) if number < 0 else digits


def set_value(node: ASTNode, value: Value) -> None:
    """Give a `comptime` expression its value: the literal replaces the operand."""
    node.metadata |= {VALUE_TYPE: value.shape, VALUE: value}
    if isinstance(value.shape, str) and value.shape in ("int8", "int32", "int64"):
        node.metadata[VALUE_INTEGER] = struct.unpack(FORMATS[value.shape], bytes.fromhex(value.value))[0]
    node.children = [literal(value, node.token)]


def use_literals(analyses: dict[str, Any]) -> None:
    """Turn each `comptime` expression of an analyzed program into its literal, which code generation knows."""
    for analysis in analyses.values():
        for node in list(analysis.typed_nodes.values()):
            if node.type == ASTType.COMPTIME_EXPRESSION:
                found = node.children[0]
                node.type, node.value, node.children = found.type, found.value, found.children
                node.metadata |= found.metadata
