"""Implicit conversions for docs/examples/02-intermediate/08d-collection-conversions.sl."""

import pytest

from conftest import find_all
from src.analyzer import SemanticAnalyzer
from src.analyzer.conversions import requires_storage_conversion
from src.analyzer.types import (
    INT32,
    INT64,
    STRING,
    CollectionType,
    MapType,
    OptionType,
    RangeType,
    TupleType,
)
from src.lexer import Lexer
from src.parser import ASTType, Parser


def conversions(body: str) -> list[tuple[str, str]]:
    source = "fn main() -> None:\n" + "\n".join(f"    {line}" for line in body.splitlines())
    tree = Parser(Lexer("program.sl", source.splitlines()).tokenize()).parse()
    types = SemanticAnalyzer(tree).analyze()["node_types"]
    return [
        (str(types[id(node.children[0])]), str(types[id(node)]))
        for node in find_all(tree, ASTType.CAST_EXPRESSION)
        if node.metadata.get("implicit_conversion")
    ]


@pytest.mark.parametrize(
    ("target", "source", "expected"),
    [
        (CollectionType("list", INT64), CollectionType("list", INT32), True),
        (CollectionType("list", INT32), CollectionType("list", INT32), False),
        (OptionType(CollectionType("list", INT64)), CollectionType("list", INT32), True),
        (OptionType(CollectionType("list", INT32)), CollectionType("list", INT32), False),
        (MapType(STRING, INT64), MapType(STRING, INT32), True),
        (TupleType((INT64, STRING)), TupleType((INT32, STRING)), True),
        (TupleType((INT64, STRING)), TupleType((INT64, STRING)), False),
        (RangeType(INT64), RangeType(INT32), True),
        (TupleType((CollectionType("list", INT64),)), TupleType((CollectionType("list", INT32),)), True),
        (INT64, INT32, False),
    ],
)
def test_only_different_storage_requires_a_conversion(target, source, expected):
    assert requires_storage_conversion(target, source) is expected


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            "let a: list[int32] = [1]\nlet b: list[int64] = a", [("list[int32]", "list[int64]")], id="declaration"
        ),
        pytest.param("let a: list[int32] = [1]\nlet b: list[int32] = a", [], id="same-type"),
        pytest.param("let a: int32 = 1\nlet b: int64 = a", [], id="scalar-binding"),
        pytest.param(
            "let f = lambda n: int32 -> int32 => n\nlet a = [f]\nlet b: list[list[Callable[int32, int32]]] = [a]",
            [],
            id="callable-names",
        ),
        pytest.param("let b: list[int64] = [3, 4]", [], id="literal"),
        pytest.param("let a: int32 = 1\nlet b: list[int64] = [a, 2]", [("int32", "int64")], id="element"),
        pytest.param("let a: int32 = 1\nlet b: list[int64] = []\nb.append(a)", [("int32", "int64")], id="append"),
    ],
)
def test_conversion_is_inserted_once_and_only_where_needed(body, expected):
    assert conversions(body) == expected


KEYS = """let wide: int64 = 1
let numbers: set[int64] = {1, 2}
let names: map[int64, string] = {1: 'a'}
let empty: map[float64, string] = {}
let floats: set[float64] = {}
"""


@pytest.mark.parametrize(
    "statement",
    [
        "let a: set[float64] = numbers",
        "let a: map[float64, string] = names",
        "let a: list[set[float64]] = [numbers]",
        "let a: Option[set[float64]] = numbers",
        "let a: set[float64] = {wide}",
        "let a = [numbers]\nlet b: list[set[float64]] = [...a]",
        "let a: map[float64, string] = {wide: 'a'}",
        "let a: set[tuple[float64, string]] = {(wide, 'a')}",
        "let narrow: int32 = 1\nlet a: set[float32] = {narrow}",
        "empty.set(wide, 'a')",
        "print(empty.get(wide, 'a'))",
        "print(floats.contains(wide))",
        "(floats,) := (numbers,)",
        "let count = 1\nlet pair = (numbers, 2)\n(floats, count) := pair",
        "let maybe: Option[set[float64]] = None\n(maybe,) := (numbers,)",
        "let rest = (floats, 1)\nlet count = 1\n(count, ...rest) := (1, numbers, 1)",
    ],
)
def test_key_conversion_that_can_merge_keys_is_rejected(statement: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        conversions(KEYS + statement)
    assert any("can merge different keys" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    "statement",
    [
        "let a: set[float64] = {1, -2, 3.5}",
        "let narrow: set[int32] = {1}\nlet a: set[float64] = narrow\nlet b: set[int64] = narrow",
        "let a: map[string, float64] = {'a': wide}",
        "let a: set[float64] = {float64(wide)}",
        "let a: list[int64] = [1]\nlet b: list[float64] = a",
        "let count = 1\n(floats, empty, count) := ({1}, {2: 'a'}, 3)",
    ],
)
def test_conversion_that_keeps_keys_different_is_accepted(statement: str) -> None:
    conversions(KEYS + statement)


def test_iterator_converts_only_to_a_wider_element_type() -> None:
    conversions("let a: list[int32] = [1]\nlet b: Iterator[int64] = iter(a)")
    with pytest.raises(ExceptionGroup) as error:
        conversions("let a: list[int64] = [1]\nlet b: Iterator[int32] = iter(a)")
    assert any("Iterator[int64]" in str(item) for item in error.value.exceptions)
