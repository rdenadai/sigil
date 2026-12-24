"""The `comptime` operator, for docs/examples/04-expert/33-comptime.sl."""

from __future__ import annotations

import pytest

from conftest import find_all
from src.parser import ASTType, ParserError


@pytest.mark.parametrize(
    ("expression", "operand", "whole"),
    [
        ("comptime f(1)", ASTType.CALL_EXPRESSION, ASTType.COMPTIME_EXPRESSION),
        ("comptime f(1).size", ASTType.CLASS_MEMBER_ACCESS, ASTType.COMPTIME_EXPRESSION),
        ("comptime -x", ASTType.UNARY_EXPRESSION, ASTType.COMPTIME_EXPRESSION),
        ("comptime (a + b)", ASTType.BINARY_EXPRESSION, ASTType.COMPTIME_EXPRESSION),
        ("comptime a + b", ASTType.IDENTIFIER, ASTType.BINARY_EXPRESSION),
        ("comptime comptime a", ASTType.COMPTIME_EXPRESSION, ASTType.COMPTIME_EXPRESSION),
        ("-comptime a", ASTType.IDENTIFIER, ASTType.UNARY_EXPRESSION),
    ],
)
def test_it_binds_like_a_unary_operator(parse, expression: str, operand: ASTType, whole: ASTType) -> None:
    tree = parse(f"const VALUE = {expression}\n")
    assert tree["body"][0].children[0].type == whole
    assert find_all(tree["body"][0], ASTType.COMPTIME_EXPRESSION)[0].children[0].type == operand


def test_it_is_an_array_length(parse) -> None:
    tree = parse("let values: array[int32, comptime f(1)] = ![1]\n")
    assert tree["uses_comptime"]
    assert not parse("let values: array[int32, 1] = ![1]\n").get("uses_comptime")


@pytest.mark.parametrize("source", ["let x = comptime\n", "let comptime = 1\n", "comptime fn f() -> None:\n    pass\n"])
def test_other_uses_are_rejected(parse, source: str) -> None:
    with pytest.raises((ParserError, ExceptionGroup)):
        parse(source)
