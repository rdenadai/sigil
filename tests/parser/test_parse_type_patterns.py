"""Type patterns and type tests, for docs/examples/03-advanced/15f-union-patterns.sl."""

from typing import Any, Callable

import pytest

from conftest import find_all, find_first
from src.lexer import TokenAnnotationTypes
from src.parser import ASTType


def _arm_patterns(ast: dict[str, Any]) -> list[Any]:
    return [arm.children[0] for arm in find_all(ast, ASTType.MATCH_ARM)]


def test_type_pattern_heads(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "match value:\n"
        "    n: int32 => n\n"
        "    _: string => 0\n"
        "    (a, b): tuple[int32, string] => a\n"
        "    [first, ...rest]: list[int32] => first\n"
        "    Pair { left }: Pair[int32] => left\n"
    )
    patterns = _arm_patterns(ast)
    assert [pattern.type for pattern in patterns] == [ASTType.TYPE_PATTERN] * 5
    heads = [pattern.children[0].type for pattern in patterns]
    assert heads == [
        ASTType.IDENTIFIER_PATTERN,
        ASTType.WILDCARD_PATTERN,
        ASTType.TUPLE_PATTERN,
        ASTType.LIST_PATTERN,
        ASTType.STRUCT_PATTERN,
    ]
    assert patterns[0].metadata["pattern_type"].value == TokenAnnotationTypes.INT32
    assert patterns[4].metadata["pattern_type"].type == ASTType.GENERIC_TYPE


def test_type_pattern_with_union_guard_or_and_as(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "match value:\n"
        "    n: Union[int64, float64] => 1\n"
        "    n: int32 if n < 0 => 2\n"
        "    _: int32 or _: int64 => 3\n"
        "    p: Point as whole => 4\n"
    )
    union, guarded, alternatives, binding = find_all(ast, ASTType.MATCH_ARM)
    assert union.children[0].metadata["pattern_type"].type == ASTType.GENERIC_TYPE
    assert len(guarded.children) == 3
    assert alternatives.children[0].type == ASTType.OR_PATTERN
    assert [child.type for child in alternatives.children[0].children] == [ASTType.TYPE_PATTERN] * 2
    assert binding.children[0].type == ASTType.BINDING_PATTERN
    assert binding.children[0].children[0].type == ASTType.TYPE_PATTERN


def test_type_pattern_inside_record_field(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("match shape:\n    Shape { at: p: Point } => p\n    _ => 0\n")
    field = find_first(ast, ASTType.STRUCT_PATTERN).children[0]
    assert field.value == "at"
    assert field.children[0].type == ASTType.TYPE_PATTERN
    assert field.children[0].children[0].value == "p"


def test_type_wildcard_may_appear_in_any_arm(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("match value:\n    _: int32 => 1\n    _: string => 2\n")
    assert len(find_all(ast, ASTType.TYPE_PATTERN)) == 2


def test_catch_requires_parentheses_for_type_pattern(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "fn main() -> None:\n"
        "    try:\n"
        "        run()\n"
        "    catch (e: ParseError):\n"
        "        print(1)\n"
        "    catch e:\n"
        "        print(2)\n"
    )
    first, second = find_all(ast, ASTType.CATCH_CLAUSE)
    assert first.value.type == ASTType.TYPE_PATTERN
    assert second.value.type == ASTType.IDENTIFIER_PATTERN


@pytest.mark.parametrize(
    ("operand", "kind"),
    [
        ("int64", ASTType.IDENTIFIER),
        ("string", ASTType.IDENTIFIER),
        ("Union[int32, string]", ASTType.GENERIC_TYPE),
        ("Option[int32]", ASTType.GENERIC_TYPE),
        ("Box[string]", ASTType.GENERIC_TYPE),
        ("list[int32]", ASTType.GENERIC_TYPE),
        ("any[int32]", ASTType.JUNCTION_TYPE),
    ],
)
def test_is_with_type_operand(parse: Callable[[str], dict[str, Any]], operand: str, kind: ASTType) -> None:
    ast = parse(f"let ok = value is {operand}\nlet no = value is not {operand}\n")
    positive, negative = find_all(ast, ASTType.TYPE_TEST)
    assert positive.value == "is"
    assert negative.value == "is not"
    assert positive.children[0].value == "value"
    assert positive.metadata["test_type"].type == kind


@pytest.mark.parametrize("operand", ["None", "other", "items[0]", "CONSTANTS[0]", "any(1, 2)"])
def test_is_with_value_operand_stays_identity(parse: Callable[[str], dict[str, Any]], operand: str) -> None:
    ast = parse(f"let ok = value is {operand}\n")
    assert find_first(ast, ASTType.TYPE_TEST) is None
    assert find_first(ast, ASTType.LOGICAL_EXPRESSION) is not None


def test_type_test_binds_tighter_than_and(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("let ok = value is int64 and value > 0\n")
    logical = find_first(ast, ASTType.LOGICAL_EXPRESSION)
    assert logical.children[0].type == ASTType.TYPE_TEST
