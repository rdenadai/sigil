"""Analysis of nested expressions grows with their depth (docs/examples/02-intermediate/10-pipe-operator.sl)."""

import cProfile

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser

pytestmark = pytest.mark.performance

SOURCE = """class P:
    pub n: int32
    fn new(n: int32):
        self.n = n
fn f(a: int32) -> int32:
    return a
fn main() -> None:
    let y = 1
    print({value})
"""


def _calls(value: str) -> int:
    lines = SOURCE.replace("{value}", value).splitlines()
    ast = Parser(Lexer("growth.sl", lines).tokenize(), lines).parse()
    with cProfile.Profile() as profile:
        SemanticAnalyzer(ast).analyze()
    return sum(entry.callcount for entry in profile.getstats())


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("(- P(", ").n)"),
        ("((y == 1 ? ", " : 2) |> f)"),
        ("(P(", " |> f).n |> f)"),
        ("(1 |> max(f(", ") |> f))"),
    ],
    ids=["negated member", "piped choice", "piped receiver", "piped argument"],
)
def test_nested_expressions_are_analyzed_once(start: str, end: str) -> None:
    # Twice the depth: a second visit at each level is about 60 times the work here.
    small, large = (_calls(start * depth + "1" + end * depth) for depth in (6, 12))
    assert large < 5 * small, (small, large)


@pytest.mark.parametrize(
    ("first", "step"),
    [("y == 1", " and y == 1"), ("y", " |> f"), ("'a'", ".trim()")],
    ids=["logical", "pipe", "method"],
)
def test_a_long_chain_is_compiled_in_linear_work(first: str, step: str) -> None:
    def calls(length: int) -> int:
        lines = SOURCE.replace("{value}", first + step * length).splitlines()
        ast = Parser(Lexer("growth.sl", lines).tokenize(), lines).parse()
        with cProfile.Profile() as profile:
            CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()
        return sum(entry.callcount for entry in profile.getstats())

    # The differences leave out the fixed cost of a program. A search from each level makes the second about twice.
    short, middle, long = (calls(length) for length in (100, 200, 300))
    assert long - middle < 1.1 * (middle - short), (short, middle, long)
