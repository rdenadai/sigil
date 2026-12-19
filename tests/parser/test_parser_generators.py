"""Parser coverage for docs/examples/04-expert/21b-generators.sl."""

from collections.abc import Callable
from typing import Any

import pytest

from conftest import find_first
from src.parser import ASTType


def test_generator_yield_and_delegation(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "fn counter(start: int32) -> Iterator[int32]:\n    yield start\n    yield from [start + 1, start + 2]\n"
    )
    statement = find_first(ast, ASTType.YIELD_STATEMENT)
    assert statement is not None
    assert statement.children[0].value == "start"
    delegation = find_first(ast, ASTType.YIELD_FROM_STATEMENT)
    assert delegation is not None
    assert delegation.children[0].type == ASTType.LIST_LITERAL


def test_bare_yield_is_rejected(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup) as error:
        parse("fn counter() -> Iterator[int32]:\n    yield\n")

    rejection = error.value.exceptions[0]
    assert rejection.message == "yield requires a value"
    assert (rejection.line, rejection.column) == (2, 5)


def test_yield_is_not_an_expression(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup):
        parse("fn counter() -> Iterator[int32]:\n    let value = yield 1\n")
