"""Matrix literals: the joined `m![`, the shape, and the literals that have no shape.

Coverage program: docs/examples/02-intermediate/24-matrices.sl.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from conftest import find_all, find_first
from src.parser import ASTType

Parse = Callable[[str], dict[str, Any]]


@pytest.mark.parametrize(
    ("literal", "shape"),
    [
        ("m![]", (0,)),
        ("m![1, 2, 3]", (3,)),
        ("m![1, 2, 3,]", (3,)),
        ("m![[1, 2, 3], [4, 5, 6]]", (2, 3)),
        ("m![[], []]", (2, 0)),
        ("m![[[1], [2]], [[3], [4]], [[5], [6]]]", (3, 2, 1)),
        ("m![\n        [1, 2],\n        [3, 4],\n    ]", (2, 2)),
        ("m![f(1), a[0], -x]", (3,)),
    ],
)
def test_literal_has_a_shape_and_its_elements_in_row_major_order(
    parse: Parse, literal: str, shape: tuple[int, ...]
) -> None:
    node = find_first(parse(f"fn main() -> None:\n    let v = {literal}\n"), ASTType.MATRIX_LITERAL)
    assert node is not None and node.value == shape
    size = 1
    for length in shape:
        size *= length
    assert len(node.children) == size


def test_elements_keep_the_order_of_the_source(parse: Parse) -> None:
    node = find_first(parse("let v = m![[1, 2], [3, 4]]\n"), ASTType.MATRIX_LITERAL)
    assert node is not None and [child.value for child in node.children] == ["1", "2", "3", "4"]


@pytest.mark.parametrize(
    "expression",
    [
        "f(m![1], x=m![2])",
        "a == m![1]",
        "`{m![1]} {m![2]}`",
        "ok ? m![1] : m![2]",
        "[m![1], ![m![2]].get(0)]",
        "m![m![1].get([0])]",
    ],
)
def test_literal_is_an_ordinary_expression(parse: Parse, expression: str) -> None:
    assert find_all(parse(f"let v = {expression}\n"), ASTType.MATRIX_LITERAL)


def test_literal_in_a_match_arm(parse: Parse) -> None:
    source = "fn f(x: int32) -> Matrix:\n    return match x:\n        0 => m![1]\n        _ => m![2]\n"
    assert len(find_all(parse(source), ASTType.MATRIX_LITERAL)) == 2


def test_m_is_still_a_name(parse: Parse) -> None:
    ast = parse("fn main() -> None:\n    let m = 1\n    print(m)\n    print(m != 3)\n    let a = ![m, 1]\n")
    assert not find_all(ast, ASTType.MATRIX_LITERAL)
    assert len(find_all(ast, ASTType.ARRAY_LITERAL)) == 1


@pytest.mark.parametrize("expression", ["m ![1]", "m! [1]", "m!", "M![1]", "mm![1]"])
def test_other_spellings_are_not_a_matrix(parse: Parse, expression: str) -> None:
    with pytest.raises(ExceptionGroup):
        parse(f"let v = {expression}\n")


@pytest.mark.parametrize(
    ("literal", "message", "column"),
    [
        ("m![[1, 2], [3]]", "first row has length 2", 20),
        ("m![[1], 2]", "cannot mix", 17),
        ("m![1, [2]]", "cannot mix", 15),
        ("m![...a]", "cannot spread", 12),
        ("m!" + "[" * 33 + "]" * 33, "at most 32 dimensions", None),
    ],
)
def test_literal_without_one_shape_is_an_error(parse: Parse, literal: str, message: str, column: int | None) -> None:
    with pytest.raises(ExceptionGroup) as raised:
        parse(f"let v = {literal}\n")
    [error] = raised.value.exceptions
    assert error.code == "E0397" and message in error.message  # type: ignore[attr-defined]
    assert column is None or error.column == column  # type: ignore[attr-defined]
