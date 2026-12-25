"""A literal beside `==` or `in` takes the type of the other side, and `in` takes a range.

Coverage programs: docs/examples/01-basics/04-operators.sl, docs/examples/02-intermediate/09-ranges.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import find_all
from src.parser import ASTType
from tests.analyzer.purity.programs import errors

SETUP = """record Box[T]:
    v: T
type Port = int32 where value > 0
fn check(id: int64, small: int8, rate: float64, rates: list[float64], ports: list[Port], box: Box[float64],
         held: Option[int64], pair: tuple[int64, float64], names: map[int64, string]) -> bool:
    return """


@pytest.mark.parametrize(
    "test",
    [
        "id in [1, 4]",
        "id in []",
        "id not in {1, 4}",
        "id in (1, 4)",
        "id in ![1, 4]",
        "id in {1: 'a'}",
        "small in [1, 300]",
        "small in (1, 300)",
        "small in [1, 5000000000]",
        "rate in [1, 0.5]",
        "held in [1, None]",
        "id in 0..10",
        "small in 0..id",
        "id in 0..10 and small not in 5..=1 or id in (0..3)",
        "rates == [1, 0.1]",
        "[1, 0.1] != rates",
        "ports == [1, -1]",
        "box == Box { v: 0.1 }",
        "Box { v: 0.1 } == box",
        "pair == (1, 0.1)",
        "names == {1: 'a'}",
        "names == {}",
    ],
)
def test_the_literal_takes_the_type(tmp_path: Path, test: str) -> None:
    assert errors(tmp_path, f"{SETUP}{test}\n") == []


@pytest.mark.parametrize(
    ("test", "message"),
    [
        ("id in [1.5]", "Cannot check membership of int64 in list[float32]"),
        ("id in ['a']", "Cannot check membership of int64 in list[string]"),
        ("id in (1, 'a')", "Cannot check membership of int64 in tuple[int32, string]"),
        ("rate in 0..3", "Cannot check membership of float64 in range[int32]"),
        ("id in 0..'a'", "Range bounds must be integer types"),
        ("rates == ['a']", "Cannot compare list[float64] with list[string]"),
        ("rates == ports", "Cannot compare list[float64] with list[int32]"),
    ],
)
def test_a_literal_that_does_not_fit_is_an_error(tmp_path: Path, test: str, message: str) -> None:
    assert [found[2] for found in errors(tmp_path, f"{SETUP}{test}\n")] == [message]


def test_the_end_of_a_range_after_in_stops_before_and(parse) -> None:
    tree = parse("let a = x in 0..n + 1 and ready\nlet b = 0..n and ready\n")
    test, plain = (node.children[0] for node in find_all(tree, ASTType.VARIABLE_DECLARATION))
    assert test.type == ASTType.LOGICAL_EXPRESSION
    membership = test.children[0]
    assert membership.children[1].type == ASTType.RANGE_EXPRESSION
    assert membership.children[1].children[1].type == ASTType.BINARY_EXPRESSION
    assert plain.type == ASTType.RANGE_EXPRESSION
