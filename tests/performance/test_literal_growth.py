"""Analysis of nested literals grows with their depth (docs/examples/02-intermediate/08h-empty-literals.sl)."""

import cProfile
from collections.abc import Callable

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser

pytestmark = pytest.mark.performance


def _calls(value: str) -> int:
    lines = f"fn main() -> None:\n    let n = 1\n    let a = {value}\n".splitlines()
    ast = Parser(Lexer("growth.sl", lines).tokenize(), lines).parse()
    with cProfile.Profile() as profile:
        SemanticAnalyzer(ast).analyze()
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


def _expect_quadratic(value: Callable[[int], str]) -> None:
    # Twice the depth: 4 times the work when it is quadratic, 8 times when it is cubic.
    assert _calls(value(24)) < 6 * _calls(value(12))
