"""The value of a clause that no run can change: literals, comparisons, and `and`, `or` and `not` of them."""

from collections.abc import Callable, Mapping
from itertools import product
from math import inf
from operator import eq, floordiv, ge, gt, le, lt, mod, ne
from struct import pack, unpack
from typing import Any

from src.comptime.values import VALUE_TYPE
from src.lexer import TokenKeyword, TokenOperator
from src.lexer.scanners import decode_integer_literal, decode_string_value
from src.parser.schema import ASTNode, ASTType

Constant = bool | int | float | str
# With this name among the values, `len` of a string is known too. No source can spell it.
LENGTHS = ".len"
# The metadata of a name in a condition that is a constant of a module: its value.
MODULE_CONSTANT = "module_constant"

COMPARISONS = {
    TokenOperator.EQUAL_EQUAL: eq,
    TokenOperator.NOT_EQUAL: ne,
    TokenOperator.LESS: lt,
    TokenOperator.LESS_EQUAL: le,
    TokenOperator.GREATER: gt,
    TokenOperator.GREATER_EQUAL: ge,
}
# Of two positive numbers, so that no type can overflow or round in another way.
_DIVISIONS = {TokenOperator.MOD: mod, TokenOperator.FLOOR_DIV: floordiv}


def _compare_floats(comparison: Callable[[Any, Any], bool], left: Constant, right: Constant) -> bool | None:
    """Compare numbers when each precision that the program can give them has the same answer."""
    if isinstance(left, bool | str) or isinstance(right, bool | str):
        return None
    pairs = product(*((float(value), _single(value)) for value in (left, right)))
    answers = {comparison(*pair) for pair in pairs}
    return answers.pop() if len(answers) == 1 else None


def _single(value: int | float) -> float:
    try:
        return unpack("f", pack("f", value))[0]
    except OverflowError:
        return inf if value > 0 else -inf


def _compare(operator: object, left: Constant | None, right: Constant | None) -> bool | None:
    comparison = COMPARISONS.get(operator)  # type: ignore[call-overload]
    if comparison is None or left is None or right is None:
        return None
    if isinstance(left, float) or isinstance(right, float):
        return _compare_floats(comparison, left, right)
    if type(left) is not type(right):
        return None
    if isinstance(left, bool | str) and comparison not in (eq, ne):
        return None
    return comparison(left, right)


def constant(node: ASTNode, values: Mapping[str, Constant]) -> Constant | None:
    """Return the value of an expression whose names have these values, or None if only a run can tell."""
    if MODULE_CONSTANT in node.metadata:
        return node.metadata[MODULE_CONSTANT]
    if node.type == ASTType.BOOLEAN_LITERAL:
        return node.value == "true"
    if node.type == ASTType.STRING_LITERAL:
        try:
            return decode_string_value(str(node.value))
        except ValueError:
            return None
    if node.type == ASTType.INTEGER_LITERAL:
        try:
            return decode_integer_literal(str(node.value))
        except ValueError:
            return None
    if node.type == ASTType.FLOAT_LITERAL:
        return float(str(node.value).replace("_", ""))
    if node.type == ASTType.COMPTIME_EXPRESSION and VALUE_TYPE in node.metadata:
        return constant(node.children[0], {})
    if node.type == ASTType.IDENTIFIER:
        return values.get(str(node.value))
    if node.type == ASTType.CALL_EXPRESSION and node.value == "len" and LENGTHS in values and len(node.children) == 1:
        text = constant(node.children[0], values)
        return len(text) if isinstance(text, str) else None
    if node.type not in {
        ASTType.UNARY_EXPRESSION,
        ASTType.LOGICAL_EXPRESSION,
        ASTType.BINARY_EXPRESSION,
        ASTType.CHAINED_COMPARISON_EXPRESSION,
    }:
        return None
    operands = [constant(child, values) for child in node.children]
    if node.type == ASTType.CHAINED_COMPARISON_EXPRESSION:
        links = [
            _compare(operator, *pair)
            for operator, pair in zip(node.value, zip(operands, operands[1:], strict=False), strict=True)
        ]
        return False if False in links else None if None in links else True
    if node.type == ASTType.UNARY_EXPRESSION:
        operand = operands[0]
        if node.value == TokenKeyword.NOT and isinstance(operand, bool):
            return not operand
        if node.value == TokenOperator.MINUS and type(operand) in {int, float}:
            return -operand  # type: ignore[operator]
        return None
    if len(operands) != 2:
        return None
    left, right = operands
    # The analysis writes the operands of arithmetic around its operator.
    operator = node.value[1] if isinstance(node.value, list) else node.value
    if operator in {TokenKeyword.AND, TokenKeyword.OR}:
        # A left side that is not known can stop the program, so the right side decides nothing alone.
        if isinstance(left, bool) and left is (operator == TokenKeyword.OR):
            return left
        return right if isinstance(left, bool) else None
    if operator in _DIVISIONS:
        if type(left) is int and type(right) is int and left >= 0 and right > 0:
            return _DIVISIONS[operator](left, right)
        return None
    return _compare(operator, left, right)


def is_decided(condition: ASTNode) -> bool:
    """Whether `constant` can tell what a condition of `value` gives for every literal."""
    if condition.type in {ASTType.CLASS_MEMBER_ACCESS, ASTType.BINARY_EXPRESSION, ASTType.JUNCTION_LITERAL}:
        return False
    if condition.type == ASTType.CALL_EXPRESSION and condition.value != "len":
        return False
    if condition.type == ASTType.IDENTIFIER and condition.value != "value":
        return False
    return all(map(is_decided, condition.children))
