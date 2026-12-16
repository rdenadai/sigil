"""Rejected calls to builtin methods, for the examples that docs/examples/README.md lists as methods."""

from textwrap import indent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser

PRELUDE = """record Entry:
    count: int32

fn any_order[T](values: list[T]) -> None:
    PLACEHOLDER

fn main() -> None:
    let numbers: list[int32] = [1, 2]
    let wide: list[float64] = [1.0]
    let flags: list[bool] = [true]
    let entries: list[Entry] = [Entry { count: 1 }]
    let nested: list[list[int32]] = [[1]]
    let either = any(numbers, [3])
"""


def analyze(body: str, generic: str = "values.len()") -> None:
    source = PRELUDE.replace("PLACEHOLDER", generic) + indent(body, "    ")
    SemanticAnalyzer(Parser(Lexer("methods.sl", source.splitlines()).tokenize()).parse()).analyze()


def errors(body: str, generic: str = "values.len()") -> str:
    with pytest.raises(ExceptionGroup) as raised:
        analyze(body, generic)
    return "\n".join(str(error) for error in raised.value.exceptions)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("numbers.set(0, 'a')", "string"),
        ("numbers.set(0)", "expects 2 arguments, got 1"),
        ("numbers.insert('a', 1)", "string"),
        ("numbers.insert(0, 1.5)", "float"),
        ("numbers.remove()", "expects 1 arguments, got 0"),
        ("numbers.remove(1.5)", "float"),
        ("numbers.contains('a')", "string"),
        ("numbers.pop(1)", "list.pop expects no arguments"),
        ("numbers.sort(1)", "list.sort expects no arguments"),
        ("let x: int32 = numbers.pop()", "Option"),
        ("let x: int32 = numbers.contains(1)", "bool"),
        ("flags.sort()", "list.sort does not support element type bool"),
        ("entries.sort()", "list.sort does not support element type Entry"),
        ("nested.sort()", "list.sort does not support element type list"),
        ("entries.contains(entries.get(0))", "list.contains does not support element type Entry"),
        ("nested.contains([1])", "list.contains does not support element type list"),
        ("numbers.missing()", "Unknown collection member 'missing'"),
    ],
)
def test_invalid_list_calls_are_rejected(body: str, message: str) -> None:
    assert message in errors(body)


def test_generic_lists_cannot_be_sorted() -> None:
    assert "list.sort does not support element type T" in errors("", generic="values.sort()")


@pytest.mark.parametrize(
    "call",
    ["append(1)", "set(0, 1)", "insert(0, 1)", "remove(0)", "pop()", "sort()", "reverse()", "clear()"],
)
def test_junction_members_reject_mutation(call: str) -> None:
    assert "Cannot mutate frozen collection members of a junction" in errors(f"either.{call}")


def test_junction_members_accept_queries() -> None:
    analyze("print(either.contains(1))")


def test_list_arguments_widen_to_the_element_type() -> None:
    analyze("let small: int32 = 1\nwide.set(0, small)\nwide.insert(0, small)\nprint(wide.contains(small))")
