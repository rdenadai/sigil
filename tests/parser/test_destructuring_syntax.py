"""Parser coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from conftest import find_first
from src.parser import ASTType


def test_tuple_rest_declaration_parses(parse):
    parse("""
fn main() -> None:
    let (first, ...rest) = (1, 2, 3)
""")


def test_record_destructuring_parses(parse):
    parse("""
record Point:
    x: int32
    y: int32

fn main() -> None:
    let Point { x, y: height } = Point { x: 1, y: 2 }
""")


def test_const_destructuring_is_rejected(parse):
    with pytest.raises(ExceptionGroup):
        parse("fn main() -> None:\n    const (a, b) = (1, 2)\n")


@pytest.mark.parametrize("pattern", ["(first, ...rest, last)", "(...a, ...b)", "(...(x, y),)", "(...rest)", "(,)"])
def test_rejects_invalid_rest_patterns(parse, pattern):
    with pytest.raises(ExceptionGroup):
        parse(f"fn main() -> None:\n    let {pattern} = (1, 2, 3)\n")


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [("(x)", ASTType.IDENTIFIER_PATTERN), ("(x,)", ASTType.TUPLE_PATTERN), ("()", ASTType.TUPLE_PATTERN)],
)
def test_grouping_and_tuple_pattern_shapes(parse, pattern, expected):
    ast = parse(f"fn main() -> None:\n    let {pattern} = (1,)\n")
    declaration = find_first(ast, ASTType.DESTRUCTURING_DECLARATION)
    assert declaration is not None
    assert declaration.children[1].type == expected
