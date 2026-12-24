"""The values that an evaluation gives back, and the literals that stand for them in the program."""

from __future__ import annotations

import math
import struct
from collections.abc import Callable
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
    shape = value.shape
    if isinstance(shape, str):
        node = _scalar_literal(shape, value.value, token)
    else:
        node = _data_literal(shape, value.value, token) or _build(value, token, literal)
    node.metadata[SHAPE] = shape
    return node


def open_literal(value: Value, token: Any) -> tuple[ASTNode, list[ASTNode]]:
    """Write a value as a literal whose parts are `comptime` expressions that still need `set_value`."""
    parts: list[ASTNode] = []

    def part(value: Value, token: Any) -> ASTNode:
        parts.append(ASTNode(ASTType.COMPTIME_EXPRESSION, None, [], token, {VALUE: value}))
        return parts[-1]

    return _build(value, token, part), parts


def _data_literal(shape: list, value: Any, token: Any) -> ASTNode | None:
    """The literal of a collection of scalars, or None for another value."""
    if not all(map(is_scalar, shape[1:3] if shape[0] == "map" else shape[1:2])):
        return None
    if shape[0] == "map":
        return ASTNode(ASTType.MAP_LITERAL, None, [], token, {ARRAY_DATA: tuple(map(bytes.fromhex, value))})
    if shape[0] in _COLLECTIONS:
        return ASTNode(_COLLECTIONS[shape[0]], None, [], token, {ARRAY_DATA: bytes.fromhex(value)})
    return None


def _build(value: Value, token: Any, part: Callable[[Value, Any], ASTNode]) -> ASTNode:
    """Write a value that has parts, each as `part` writes it."""
    assert isinstance(value.shape, list)
    what, *shapes = value.shape

    def written(shape: Shape, item: Any) -> ASTNode:
        return part(Value(shape, item, value.fields), token)

    def fields(names: list, items: list) -> list[ASTNode]:
        return [
            ASTNode(ASTType.NAMED_ARGUMENT, name, [written(shape, item)], token)
            for (name, shape), item in zip(names, items, strict=True)
        ]

    if what in _COLLECTIONS:
        items = [written(shapes[0], item) for item in _items(shapes[0], value.value)]
        return ASTNode(_COLLECTIONS[what], None, items, token)
    if what == "map":
        entries = [
            ASTNode(ASTType.MAP_ENTRY, None, [written(*item) for item in zip(shapes, pair, strict=True)], token)
            for pair in zip(*map(_items, shapes, value.value), strict=True)
        ]
        return ASTNode(ASTType.MAP_LITERAL, None, entries, token)
    if what == "tuple":
        items = [written(*item) for item in zip(shapes, value.value, strict=True)]
        return ASTNode(ASTType.TUPLE_LITERAL, None, items, token)
    if what == "option":
        if value.value is None:
            return ASTNode(ASTType.NONE_LITERAL, None, [], token)
        inner = written(shapes[0], value.value[0])
        return ASTNode(ASTType.CAST_EXPRESSION, None, [inner], token, {"implicit_conversion": True})
    described = value.fields[key_of(value.shape)]
    if what == "record":
        return ASTNode(ASTType.RECORD_LITERAL, shapes[0], fields(described, value.value), token)
    name, names = described[value.value[0]]
    # Only the qualified name tells the code generation that this is a variant.
    return ASTNode(ASTType.RECORD_LITERAL, f"{shapes[0]}.{name}", fields(names, value.value[1:]), token)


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


def integer_of(value: Value) -> int | None:
    if isinstance(value.shape, str) and value.shape in ("int8", "int32", "int64"):
        return struct.unpack(FORMATS[value.shape], bytes.fromhex(value.value))[0]
    return None


def set_value(node: ASTNode, value: Value) -> None:
    """Give a `comptime` expression its value: the literal replaces the operand."""
    node.metadata |= {VALUE_TYPE: value.shape, VALUE: value}
    if (number := integer_of(value)) is not None:
        node.metadata[VALUE_INTEGER] = number
    node.children = [literal(value, node.token)]


def use_literals(analyses: dict[str, Any]) -> None:
    """Turn each `comptime` expression of an analyzed program into its literal, which code generation knows."""
    for analysis in analyses.values():
        for node in list(analysis.typed_nodes.values()):
            if node.type == ASTType.COMPTIME_EXPRESSION:
                found = node.children[0]
                node.type, node.value, node.children = found.type, found.value, found.children
                node.metadata |= found.metadata
