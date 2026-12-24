"""The value of a clause that no run can change: literals, comparisons, and `and`, `or` and `not` of them."""

from collections.abc import Mapping
from operator import eq, floordiv, ge, gt, le, lt, mod, ne

from src.lexer import TokenKeyword, TokenOperator
from src.lexer.scanners import decode_integer_literal
from src.parser.schema import ASTNode, ASTType

Constant = bool | int | str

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


def _compare(operator: object, left: Constant | None, right: Constant | None) -> bool | None:
    comparison = COMPARISONS.get(operator)  # type: ignore[call-overload]
    if comparison is None or left is None or type(left) is not type(right):
        return None
    if isinstance(left, bool | str) and comparison not in (eq, ne):
        return None
    return comparison(left, right)


def constant(node: ASTNode, values: Mapping[str, Constant]) -> Constant | None:
    """Return the value of an expression whose names have these values, or None if only a run can tell."""
    if node.type == ASTType.BOOLEAN_LITERAL:
        return node.value == "true"
    if node.type == ASTType.STRING_LITERAL:
        return str(node.value)
    if node.type == ASTType.INTEGER_LITERAL:
        try:
            return decode_integer_literal(str(node.value))
        except ValueError:
            return None
    if node.type == ASTType.IDENTIFIER:
        return values.get(str(node.value))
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
        if node.value == TokenOperator.MINUS and type(operand) is int:
            return -operand
        return None
    if len(operands) != 2:
        return None
    left, right = operands
    # Arithmetic has one operator for each operand after the first.
    operator = node.value[0] if isinstance(node.value, list) else node.value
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
