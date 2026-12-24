"""Analysis of nested literals grows with their depth (docs/examples/02-intermediate/08h-empty-literals.sl)."""

import cProfile
import sys
from collections.abc import Callable, Iterator

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser

pytestmark = pytest.mark.performance


@pytest.fixture
def deep_recursion() -> Iterator[None]:
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(10_000)
    yield
    sys.setrecursionlimit(limit)


def _calls(value: str, *, generate: bool = False) -> int:
    lines = f"fn main() -> None:\n    let n = 1\n    let a = {value}\n".splitlines()
    ast = Parser(Lexer("growth.sl", lines).tokenize(), lines).parse()
    with cProfile.Profile() as profile:
        analysis = SemanticAnalyzer(ast).analyze()
        if generate:
            CodeGenerator(analysis).generate()
    return sum(entry.callcount for entry in profile.getstats())


@pytest.mark.parametrize(
    ("start", "middle", "end"),
    [
        ("[", "[1]", ", []]"),
        ("[", "n == 1 ? [] : [1]", ", []]"),
        ("n == 1 ? [] : (", "[1]", ")"),
    ],
)
def test_nested_literals_do_not_grow_cubically(start: str, middle: str, end: str) -> None:
    _expect_quadratic(lambda depth: f"{start * depth}{middle}{end * depth}")


def test_nested_maps_do_not_grow_cubically() -> None:
    _expect_quadratic(lambda depth: " == ".join("{'a': " * depth + inner + "}" * depth for inner in ("{}", "{1}")))


@pytest.mark.parametrize("generate", [False, True], ids=["analysis", "code"])
@pytest.mark.parametrize(("start", "end"), [("[", "]"), ("{'a': ", "}"), ("(", ",)")], ids=["list", "map", "tuple"])
def test_very_deep_literals_do_not_grow_cubically(start: str, end: str, generate: bool, deep_recursion: None) -> None:
    # A cubic walk that does little for each part shows only at a greater depth.
    small, large = (_calls(f"{start * depth}1{end * depth}", generate=generate) for depth in (30, 60))
    assert large < 5 * small, (small, large)


def _expect_quadratic(value: Callable[[int], str]) -> None:
    # Twice the depth: 4 times the work when it is quadratic, 8 times when it is cubic.
    assert _calls(value(24)) < 6 * _calls(value(12))
