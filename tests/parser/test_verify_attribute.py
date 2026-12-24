"""The attribute `@verify(strict)`. Coverage program: docs/examples/04-expert/32-static-verification.sl."""

from collections.abc import Callable
from typing import Any

import pytest

from conftest import find_first
from src.parser import ASTType

Parse = Callable[[str], dict[str, Any]]


@pytest.mark.parametrize(
    "header",
    [
        "fn half(x: int32) -> int32:",
        "pure fn half(x: int32) -> int32:",
        "export pure fn half(x: int32) -> int32:",
        "\n@finishes(x)\nfn half(x: int32) -> int32:",
    ],
)
def test_a_strict_function(parse: Parse, header: str) -> None:
    ast = parse(f"@verify(strict)\n{header}\n    return x\n")
    function = find_first(ast, ASTType.FUNCTION_DECLARATION)
    assert function is not None
    assert function.metadata["verify_strict"] is True
    assert find_first(ast, ASTType.DECORATOR) is None


@pytest.mark.parametrize("name", ["verify", "verify()", "verify('strict')", "verify(strict, 1)", "verify(level)"])
def test_a_decorator_can_have_the_same_name(parse: Parse, name: str) -> None:
    ast = parse(f"@{name}\nfn half(x: int32) -> int32:\n    return x\n")
    assert find_first(ast, ASTType.DECORATOR) is not None
    assert "verify_strict" not in find_first(ast, ASTType.FUNCTION_DECLARATION).metadata


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("@verify(strict)\nclass A:\n    size: int32\n", "@verify(strict) goes only before a function"),
        ("@verify(strict)\n@log\nfn end() -> None:\n    pass\n", "@verify(strict) goes only before a function"),
        ("if true:\n    @verify(strict)\n    fn end() -> None:\n        pass\n", "@verify(strict) functions"),
    ],
)
def test_misplaced(parse: Parse, source: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as raised:
        parse(source)
    assert message in str(raised.value.exceptions[0])
