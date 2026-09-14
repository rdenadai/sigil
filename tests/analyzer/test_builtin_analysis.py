"""Analyzer tests for the built-in functions.

The analyzer registers the builtins with CALLABLE placeholders and
bypasses `_bind_call_arguments` for them so the codegen can dispatch on
the argument type. These tests guard the bypass: wrong arity must still
raise a semantic error.
"""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    tokens = Lexer("builtins.sl", dedent(source).splitlines()).tokenize()
    ast = Parser(tokens).parse()
    return SemanticAnalyzer(ast).analyze()


def test_min_with_one_argument_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let v: int32 = min(3)
            """
        )
    assert any(isinstance(item, SemanticError) for item in error.value.exceptions)


def test_min_with_three_arguments_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let v: int32 = min(3, 4, 5)
            """
        )
    assert any(isinstance(item, SemanticError) for item in error.value.exceptions)


def test_max_with_no_arguments_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let v: int32 = max()
            """
        )
    assert any(isinstance(item, SemanticError) for item in error.value.exceptions)


def test_abs_with_two_arguments_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let v: int32 = abs(3, 4)
            """
        )
    assert any(isinstance(item, SemanticError) for item in error.value.exceptions)


def test_len_with_no_arguments_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let n: int32 = len()
            """
        )
    assert any(isinstance(item, SemanticError) for item in error.value.exceptions)


def test_print_with_no_arguments_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                print()
            """
        )
    assert any(isinstance(item, SemanticError) for item in error.value.exceptions)


def _find_call_node(root, name: str):
    """Walk an AST subtree and return the first node whose value is `name`.

    Mirrors the helper in tests/conftest.py but recurses into dict-shaped
    nodes as well as ASTNode objects.
    """
    from src.parser.schema import ASTType

    stack = [root]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            node_type = node.get("type")
            if node_type == ASTType.CALL_EXPRESSION and node.get("value") == name:
                return node
            stack.extend(node.get("children", []) or [])
            body = node.get("body")
            if isinstance(body, list):
                stack.extend(body)
            continue
        if node.type == ASTType.CALL_EXPRESSION and node.value == name:
            return node
        stack.extend(getattr(node, "children", []) or [])
        body = getattr(node, "body", None)
        if isinstance(body, list):
            stack.extend(body)
    raise StopIteration(f"No call to {name} found")


def test_abs_inferred_type_matches_first_argument() -> None:
    """abs returns the first argument's type. Verify the metadata is set."""
    from src.analyzer.types import INT64

    tokens = Lexer(
        "builtins.sl",
        dedent(
            """
            fn main() -> None:
                let x: int64 = 0
                let v = abs(x)
            """
        ).splitlines(),
    ).tokenize()
    ast = Parser(tokens).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    node_types = analysis["node_types"]
    abs_node = _find_call_node(ast, "abs")
    assert node_types[id(abs_node)] == INT64


def test_len_inferred_type_is_int32() -> None:
    """len always returns int32 regardless of argument type."""
    from src.analyzer.types import INT32

    tokens = Lexer(
        "builtins.sl",
        dedent(
            """
            fn main() -> None:
                let xs: list[int32] = [1, 2, 3]
                let n = len(xs)
            """
        ).splitlines(),
    ).tokenize()
    ast = Parser(tokens).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    node_types = analysis["node_types"]
    len_node = _find_call_node(ast, "len")
    assert node_types[id(len_node)] == INT32


def test_min_inferred_type_matches_first_argument() -> None:
    from src.analyzer.types import FLOAT32

    tokens = Lexer(
        "builtins.sl",
        dedent(
            """
            fn main() -> None:
                let a: float32 = 1.5
                let b: float32 = 0.5
                let v = min(a, b)
            """
        ).splitlines(),
    ).tokenize()
    ast = Parser(tokens).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    node_types = analysis["node_types"]
    min_node = _find_call_node(ast, "min")
    assert node_types[id(min_node)] == FLOAT32
