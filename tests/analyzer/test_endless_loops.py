"""Loops that never end normally, for docs/examples/01-basics/06-control-flow.sl."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def errors(body: str) -> list[str]:
    source = f"fn found(n: int32) -> int32:\n{body}"
    lines = source.splitlines()
    try:
        SemanticAnalyzer(Parser(Lexer("sample.sl", lines).tokenize(), lines).parse()).analyze()
    except ExceptionGroup as group:
        return [error.message for error in group.exceptions]
    return []


def block(*lines: str) -> str:
    return "".join(f"    {line}\n" for line in lines)


@pytest.mark.parametrize("head", ["loop:", "loop true:"])
@pytest.mark.parametrize(
    "lines",
    [
        ("    n++", "    if n > 3:", "        return n"),
        ("    n++",),
        ("    loop:", "        break", "    for i in 0..3:", "        break"),
        ("    loop n < 9:", "        n++", "        if n == 7:", "            break", "    return n"),
        ("    if n > 3:", "        return n", "    else:", "        continue"),
        ("    try:", "        n++", "    finally:", "        print(n)"),
        ("    return n", "    break"),
        ("    loop:", "        return n", "    break"),
    ],
)
def test_no_return_is_needed_after_a_loop_that_never_ends(head: str, lines: tuple[str, ...]) -> None:
    assert errors(block(head, *lines)) == []
    assert errors(block(head, *lines, "print('dead')")) == []
    assert errors(block("if n > 1:", "    return 1", "else:", f"    {head}", *(f"    {line}" for line in lines))) == []


@pytest.mark.parametrize(
    "lines",
    [
        ("loop:", "    n++", "    if n > 3:", "        break"),
        ("loop:", "    try:", "        break", "    finally:", "        print(n)"),
        ("loop:", "    if n > 3:", "        return n", "    else:", "        break"),
        ("loop:", "    loop:", "        break", "    break"),
        ("loop n > 0:", "    return n"),
        ("loop false:", "    return n"),
        ("for i in 0..3:", "    return i"),
        ("if n > 1:", "    loop:", "        n++"),
    ],
)
def test_a_loop_that_can_end_needs_a_return_after_it(lines: tuple[str, ...]) -> None:
    assert errors(block(*lines)) == ["Function 'found' must return int32 on all paths"]
    assert errors(block(*lines, "return 0")) == []


@pytest.mark.parametrize("lines", [(), ("loop:",)])
def test_a_loop_that_an_error_leaves_unchecked_adds_no_error(lines: tuple[str, ...]) -> None:
    pad = "    " * len(lines)
    branch = ("if n:", "    return 1", "else:", "    loop:", "        n++")
    assert errors(block(*lines, *(f"{pad}{line}" for line in branch))) == ["If condition requires bool"]
