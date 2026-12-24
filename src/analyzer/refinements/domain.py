"""What the condition of a refinement type says about its values, for the generators of property tests.

A domain holds every value that satisfies the condition, and maybe others: the parts of a condition that have no rule
here say nothing. So a generator still has to test each value.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace

from src.analyzer.contracts.folding import constant
from src.lexer import TokenKeyword, TokenOperator
from src.parser.schema import ASTNode, ASTType

Number = int | float
_FLIPPED = {
    TokenOperator.LESS: TokenOperator.GREATER,
    TokenOperator.LESS_EQUAL: TokenOperator.GREATER_EQUAL,
    TokenOperator.GREATER: TokenOperator.LESS,
    TokenOperator.GREATER_EQUAL: TokenOperator.LESS_EQUAL,
    TokenOperator.EQUAL_EQUAL: TokenOperator.EQUAL_EQUAL,
}


@dataclass(frozen=True, slots=True)
class Domain:
    """The ends are included; None is no limit."""

    low: Number | None = None
    high: Number | None = None
    # The value is `step * n + remainder`.
    step: int = 1
    remainder: int = 0
    shortest: int = 0
    longest: int | None = None

    def narrowed(self, low: Number | None, high: Number | None) -> Domain:
        return replace(self, low=_larger(self.low, low), high=_smaller(self.high, high))


def _larger(first: Number | None, second: Number | None) -> Number | None:
    return max((end for end in (first, second) if end is not None), default=None)


def _smaller(first: Number | None, second: Number | None) -> Number | None:
    return min((end for end in (first, second) if end is not None), default=None)


def _comparisons(condition: ASTNode) -> Iterator[tuple[object, ASTNode, ASTNode]]:
    """The comparisons that all have to be true."""
    if condition.type == ASTType.CHAINED_COMPARISON_EXPRESSION:
        yield from zip(condition.value, condition.children, condition.children[1:], strict=False)
    elif condition.type == ASTType.LOGICAL_EXPRESSION and condition.value == TokenKeyword.AND:
        for part in condition.children:
            yield from _comparisons(part)
    elif condition.type == ASTType.LOGICAL_EXPRESSION and len(condition.children) == 2:
        yield condition.value, *condition.children


def _is_value(node: ASTNode) -> bool:
    return node.type == ASTType.IDENTIFIER and node.value == "value"


def _is_length(node: ASTNode, knows_len: bool) -> bool:
    """`len(value)`, or `value.len()`."""
    if node.type == ASTType.CLASS_MEMBER_ACCESS and node.value == "value" and len(node.children) == 1:
        member = node.children[0]
        return member.type == ASTType.CALL_EXPRESSION and member.value == "len" and not member.children
    return (
        knows_len
        and node.type == ASTType.CALL_EXPRESSION
        and node.value == "len"
        and len(node.children) == 1
        and _is_value(node.children[0])
    )


def _divisor(node: ASTNode) -> int | None:
    """The `n` of `value % n`."""
    if node.type != ASTType.BINARY_EXPRESSION or len(node.children) != 2 or not _is_value(node.children[0]):
        return None
    operator = node.value[0] if isinstance(node.value, list) else node.value
    divisor = constant(node.children[1], {}) if operator == TokenOperator.MOD else None
    return divisor if type(divisor) is int and divisor > 0 else None


def _ends(operator: object, limit: Number) -> tuple[Number | None, Number | None]:
    # The number next to an integer; a float keeps its end, and the test of the value refuses that one.
    next_to = 0 if isinstance(limit, float) else 1
    if operator == TokenOperator.EQUAL_EQUAL:
        return limit, limit
    if operator in {TokenOperator.GREATER, TokenOperator.GREATER_EQUAL}:
        return limit + next_to * (operator == TokenOperator.GREATER), None
    return None, limit - next_to * (operator == TokenOperator.LESS)


def domain_of(conditions: Iterable[ASTNode], *, is_float: bool, knows_len: bool) -> Domain:
    """Read the limits of `value` in conditions that all have to be true."""
    found = Domain()
    for condition in conditions:
        for operator, left, right in _comparisons(condition):
            if operator not in _FLIPPED:
                continue
            limit = constant(right, {})
            if limit is None:
                operator, left, limit = _FLIPPED[operator], right, constant(left, {})  # type: ignore[index]
            if isinstance(limit, bool) or not isinstance(limit, int | float):
                continue
            if _is_value(left):
                found = found.narrowed(*_ends(operator, float(limit) if is_float else limit))
            elif isinstance(limit, float):
                continue
            elif _is_length(left, knows_len):
                low, high = _ends(operator, limit)
                shortest = int(max(found.shortest, low or 0))
                longest = _smaller(found.longest, high)
                found = replace(found, shortest=shortest, longest=None if longest is None else int(longest))
            elif operator == TokenOperator.EQUAL_EQUAL and found.step == 1 and (step := _divisor(left)):
                found = replace(found, step=step, remainder=limit % step)
    return found


__all__ = ["Domain", "domain_of"]
