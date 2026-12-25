"""The help of an error about a list or an array in the place of the other one."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticExceptionGroup
from src.lexer import Lexer
from src.parser import Parser

DECLARATIONS = """
record Row:
    cells: array[int32, 2] = ![0, 0]

fn total(cells: array[int32, 2]) -> int32:
    return cells.get(0) + cells.get(1)

fn first(cells: list[int32]) -> int32:
    return cells.get(0)
"""
ARRAY = "Write `![1, 2]`: an array literal starts with `!`"
LIST = "Write `[1, 2]`: a list literal has no `!`"


def helps(source: str) -> list[str | None]:
    try:
        SemanticAnalyzer(
            Parser(Lexer("main.sl", f"{DECLARATIONS}{source}\n".splitlines()).tokenize()).parse()
        ).analyze()
    except SemanticExceptionGroup as errors:
        return [error.help for error in errors.exceptions]  # type: ignore[attr-defined]
    return []


@pytest.mark.parametrize(
    ("source", "written", "right", "help"),
    [
        ("let a: array[int32, 2] = {}", "[1, 2]", "![1, 2]", ARRAY),
        ("let a: array[int8, 2] = {}", "[1, 2]", "![1, 2]", ARRAY),
        ("let a: Option[array[int32, 2]] = {}", "[1, 2]", "![1, 2]", ARRAY),
        ("let a: array[array[int32, 2], 1] = ![{}]", "[1, 2]", "![1, 2]", ARRAY),
        ("let a: list[int32] = {}", "![1, 2]", "[1, 2]", LIST),
        ("fn go() -> array[int32, 2]:\n    return {}", "[1, 2]", "![1, 2]", ARRAY),
        ("fn go() -> list[int32]:\n    return {}", "![1, 2]", "[1, 2]", LIST),
        ("fn go(a: array[int32, 2] = {}) -> None:\n    print(a)", "[1, 2]", "![1, 2]", ARRAY),
        ("let a = total({})", "[1, 2]", "![1, 2]", ARRAY),
        ("let a = first({})", "![1, 2]", "[1, 2]", LIST),
        ("let a = Row {{ cells: {} }}", "[1, 2]", "![1, 2]", ARRAY),
        ("record Other:\n    a: array[int32, 2] = {}", "[1, 2]", "![1, 2]", ARRAY),
        ("class Other:\n    pub a: array[int32, 2] = {}", "[1, 2]", "![1, 2]", ARRAY),
        ("let a: array[int32, 2] = ![0, 0]\na := {}", "[1, 2]", "![1, 2]", ARRAY),
    ],
)
def test_the_other_literal_is_suggested_and_compiles(source: str, written: str, right: str, help: str) -> None:
    assert helps(source.format(written)) == [help]
    assert helps(source.format(right)) == []


@pytest.mark.parametrize(
    ("source", "help"),
    [
        ("let a: array[int32, 3] = [1, 2]", "Write an array literal with 3 elements: `![...]`"),
        ("let a: array[string, 1] = ['x']", "Write `![...]`: an array literal starts with `!`"),
        ("let a: array[int32, 1] = ['x']", "Provide a value of type array[int32, 1]"),
        (
            "let a = [1, 2]\nlet b = total(a)",
            "A list has no fixed length. Declare the place as list[int32], or write an array literal: `![...]`",
        ),
        ("let a = first(Row { }.cells)", "`to_list(...)` copies the elements into a list, and returns a Result"),
    ],
)
def test_a_value_that_is_no_matching_literal(source: str, help: str) -> None:
    assert helps(source) == [help]


@pytest.mark.parametrize(
    "source",
    [
        "let a: tuple[int32, ...] = ()",
        "record Other:\n    a: tuple[int32, ...] = ()",
        "class Other:\n    pub a: tuple[int32, ...] = ()",
        "fn go() -> tuple[int32, ...]:\n    return ()",
        "fn go(a: tuple[int32, ...]) -> None:\n    print(a)\nlet b = go(())",
    ],
)
def test_a_tuple_of_any_length_has_an_element(source: str) -> None:
    # `(head, ...tail)` always matches such a tuple, so it cannot be empty.
    kind = "tuple[int32, ...]"
    assert helps(source) == [f"A {kind} has one element or more: use Option[{kind}] and `None`, or a list"]


def test_a_tuple_of_any_length_can_be_absent() -> None:
    assert helps("record Other:\n    a: Option[tuple[int32, ...]] = None\nlet b = Other { }") == []


RESULT = "Take the value out with `try`, `catch` or `match`"
OPTION = "Give the value for None with `??`, or take the value out with `match`"


@pytest.mark.parametrize(
    ("body", "help"),
    [
        ("twice(found())", RESULT),
        ("let b: int64 = found()", RESULT),
        ("let b = int64(text())", RESULT),
        ("twice(place())", OPTION),
        ("let b: int64 = place()", OPTION),
        ("let b = int64(word())", OPTION),
        ("let b: string = found()", "Provide a value of type string"),
        ("let b = int64(cells())", None),
    ],
)
def test_a_value_inside_a_result_or_an_option(body: str, help: str | None) -> None:
    source = f"""
fn found() -> Result[int64, string]:
    return Ok(1)
fn text() -> Result[string, string]:
    return Ok('1')
fn place() -> Option[int64]:
    return 1
fn word() -> Option[string]:
    return '1'
fn cells() -> Option[list[int32]]:
    return [1]
fn twice(value: int64) -> int64:
    return value * 2
fn run() -> Result[None, string]:
    {body}
    return Ok(None)
"""
    assert helps(source) == [help]
