"""Module bindings as array lengths; coverage program: docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError

SIGNATURE = """fn length(values: array[int32, size]) -> int32:
    return int32(values.len())
"""
MAIN = """fn main() -> int32:
    return length(![1, 2, 3])
"""


def _messages(parse, source: str) -> list[str]:
    try:
        SemanticAnalyzer(parse(source)).analyze()
    except ExceptionGroup as error:
        return [item.message for item in error.exceptions]
    except SemanticError as error:
        return [error.message]
    return []


@pytest.mark.parametrize(
    "before",
    [
        "let size = 3\nsize := 4\n",
        "let size = 3\nlet other = 0\n(size, other) := (4, 0)\n",
        "let size = 3\nlet sink = size++\n",
        "let size = 3\nlet flag = false\nlet sink = flag and (size := 4) > 0\n",
        "let size = 3\nlet sink = true ? (size := 4) : 0\n",
        "let size = 3\nlet sink = match 1:\n    1 if (size := 4) > 0 => 0\n    _ => 0\n",
        "let source = 3\nlet (_, size) = (source := 4, source)\n",
    ],
)
def test_earlier_write_makes_the_length_unknown(parse, before) -> None:
    (message,) = _messages(parse, before + SIGNATURE + MAIN)
    assert "non-negative compile-time integer" in message


@pytest.mark.parametrize(
    ("definition", "call"),
    [
        ("fn bump() -> int32:\n    return size++\n", "bump()"),
        ("fn bump(value: int32) -> int32:\n    size := value\n    return value\n", "4 |> bump"),
        (
            "class Counter:\n    pub fn bump() -> int32:\n        return size++\nlet counter = Counter()\n",
            "counter.bump()",
        ),
        ("let bump = lambda value: int32 -> int32 => (size := value)\n", "bump(4)"),
    ],
)
def test_earlier_call_that_may_write_makes_the_length_unknown(parse, definition, call) -> None:
    source = f"let size = 3\n{definition}let sink = {call}\n{SIGNATURE}{MAIN}"
    (message,) = _messages(parse, source)
    assert "non-negative compile-time integer" in message


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("let size = 3\n", "size := 4\n"),
        ("let size = 3\nfn bump() -> int32:\n    return size++\n", "let sink = bump()\n"),
        ("let size = 3\nfn other(size: int32) -> int32:\n    size := 4\n    return size\nlet sink = other(1)\n", ""),
        ("let (size, rest) = (2 + 1, 0)\nrest := 1\n", ""),
        ("", "let size = 3\n"),
    ],
)
def test_unrelated_and_later_writes_keep_the_length(parse, before, after) -> None:
    assert _messages(parse, before + SIGNATURE + after + MAIN) == []
