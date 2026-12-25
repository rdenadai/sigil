"""The help of an error about a value whose type does not fit its place."""

from __future__ import annotations

from src.analyzer.types import (
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    ArrayType,
    CollectionType,
    OptionType,
    ResultType,
    SemanticType,
    TupleType,
    UnionType,
    can_assign,
)
from src.parser.schema import ASTNode, ASTType

_NUMBERS = {INT8, INT32, INT64, FLOAT32, FLOAT64}
_SHORT = {ASTType.INTEGER_LITERAL, ASTType.FLOAT_LITERAL, ASTType.BOOLEAN_LITERAL}
_LONGEST = 6


def place_help(value: ASTNode | None, source: SemanticType, target: SemanticType, default: str | None) -> str | None:
    """Say how to write a value that fits, else ``default``.

    That is a place that can be None, the other sequence literal, the value inside of a Result or an Option,
    or a member of a union.
    """
    if source == NONE:
        return f"Only an Option can be None: declare the place as Option[{target}]"
    return _sequence_help(value, source, target) or _inner_help(source, target) or _union_help(source, target, default)


def _inner_help(source: SemanticType, target: SemanticType) -> str | None:
    """Name what takes the value out of a Result or an Option whose value fits."""
    if isinstance(source, ResultType) and can_assign(target, source.success):
        return unwrap_help(source)
    if isinstance(source, OptionType) and can_assign(target, source.inner):
        return unwrap_help(source)
    return None


def unwrap_help(source: SemanticType) -> str | None:
    if isinstance(source, ResultType):
        return "Take the value out with `try`, `catch` or `match`"
    if isinstance(source, OptionType):
        return "Give the value for None with `??`, or take the value out with `match`"
    return None


def _sequence_help(value: ASTNode | None, source: SemanticType, target: SemanticType) -> str | None:
    while isinstance(target, OptionType):
        target = target.inner
    if isinstance(target, TupleType) and target.variadic and source == TupleType(()):
        return f"A {target} has one element or more: use Option[{target}] and `None`, or a list"
    if isinstance(target, ArrayType) and isinstance(source, CollectionType) and source.name.startswith("list["):
        if value is None or value.type != ASTType.LIST_LITERAL:
            return f"A list has no fixed length. Declare the place as {source}, or write an array literal: `![...]`"
        if not _fits(target.element, source.element):
            return None
        if len(value.children) != target.length:
            return f"Write an array literal with {target.length} elements: `![...]`"
        return f"Write `![{_elements(value)}]`: an array literal starts with `!`"
    if isinstance(target, CollectionType) and target.name.startswith("list[") and isinstance(source, ArrayType):
        if value is None or value.type != ASTType.ARRAY_LITERAL:
            return "`to_list(...)` copies the elements into a list, and returns a Result"
        if _fits(target.element, source.element):
            return f"Write `[{_elements(value)}]`: a list literal has no `!`"
    return None


def _union_help(source: object, target: object, default: str | None) -> str | None:
    """Suggest taking a member out when a union is used where one of its members is expected."""
    if not isinstance(source, UnionType):
        return default
    wanted = target.members if isinstance(target, UnionType) else (target,)
    if not set(wanted) <= set(source.members):
        return default
    return f"Take the {target} member out with `match` or an `is {target}` test"


def _fits(target: SemanticType, source: SemanticType) -> bool:
    """Whether the elements of a literal can have the other type; a number takes the type of its place."""
    target = target.wide or target
    return can_assign(target, source) or target in _NUMBERS and source in _NUMBERS


def _elements(literal: ASTNode) -> str:
    if len(literal.children) > _LONGEST or any(child.type not in _SHORT for child in literal.children):
        return "..."
    return ", ".join(str(child.value) for child in literal.children)


__all__ = ["place_help", "unwrap_help"]
