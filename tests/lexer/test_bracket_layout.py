"""Line breaks and indentation have no meaning inside brackets (docs/examples/01-basics/01-comments-and-layout.sl)."""

import pytest

from src.lexer import Lexer, TokenIndentation
from src.parser import Parser
from src.parser.schema import ParserError


def _layout(source: str) -> list[str]:
    tokens = Lexer("layout.sl", source.splitlines()).tokenize()
    return [str(token.type) for token in tokens if isinstance(token.type, TokenIndentation)]


def _parse(source: str) -> list:
    lines = source.splitlines()
    return Parser(Lexer("layout.sl", lines).tokenize(), lines).parse()["body"]


def _errors(source: str) -> list[tuple[int | None, int | None]]:
    with pytest.raises(ExceptionGroup) as raised:
        _parse(source)
    return [(error.line, error.column) for error in raised.value.exceptions if isinstance(error, ParserError)]


@pytest.mark.parametrize(
    ("broken", "joined"),
    [
        ("print([\n1, 2])", "print([ 1, 2])"),
        ("print(\n            1,\n  2\n        )", "print( 1, 2 )"),
        ("let x = (\n1 +\n# comment\n\n   2\n)", "let x = ( 1 + 2 )"),
        ("let m = {\n1:\n2,\n  3: 4,\n}", "let m = { 1: 2, 3: 4, }"),
        ("let p = P {\nx: 1,\n        y: 2 }", "let p = P { x: 1, y: 2 }"),
        ("let f: map[\nint32,\n        list[\n  int32]] = g()", "let f: map[ int32, list[ int32]] = g()"),
        ("let f = lambda x => g(\nx,\n1)", "let f = lambda x => g( x, 1)"),
        ("let t = `{f('(')}`\n    print(\n1)", "let t = `{f('(')}`\n    print( 1)"),
        ("fn g(\na: int32,\n            b: int32\n) -> int32:\n        return a", None),
        ("match p:\n        (1,\n2) => print(1)\n        _ => print(2)", None),
        ("print(a.\nb.  # note\n\n        c)", "print(a. b. c)"),
        ("print(a\n.b\n    .c)", "print(a .b .c)"),
        ("print(a[\n0\n].b(\n1))", "print(a[ 0 ].b( 1))"),
    ],
)
def test_a_bracket_may_span_lines_at_any_indentation(broken: str, joined: str | None) -> None:
    body = _parse(f"fn main() -> None:\n    {broken}\n    print(3)\nprint(4)\n")

    assert [str(node.type) for node in body] == ["MainDeclaration", "CallExpression"]
    assert body[0].children[-1].value == "print"
    if joined is not None:
        assert _layout(f"fn f():\n    {broken}\n") == _layout(f"fn f():\n    {joined}\n")


@pytest.mark.parametrize(
    "source",
    [
        "print(match p:\n    1 => 2\n    _ => 3\n)\n",
        "print(match p:\n    1 => 2\n    _ => 3)\n",
        "print(match p:\n    1 => 2\n    _ => 3\n        )\n",
        "print([\n  match p:\n\n     1 => 2\n     _ => match q:\n       1 => 2\n       _ => 3\n , 4])\n",
        "print({match (\np):\n    1 => f(\n2)\n    _ => 3\n:\n4})\n",
        "print(match a ? b :\nc:\n    1 => 2\n    _ => 3\n)\n",
        "print(match a ? match b:\n    _ => 1\n: 2:\n    _ => 3\n)\n",
        "print(match a ? match b ? 1 : 2:\n    _ => 1\n: match c:\n    _ => 1\n:\n    _ => 3)\n",
        "print(handle f(\n1):\n    effect E.a() => resume 1\n    effect E.b():\n        let x = 1\n"
        "        if x:\n            print(1)\n        return resume x)\n",
    ],
)
def test_a_match_or_handle_inside_brackets_keeps_its_block(source: str) -> None:
    assert [str(node.type) for node in _parse(source + "print(5)\n")] == ["CallExpression", "CallExpression"]


def test_a_block_inside_brackets_must_be_deeper_than_its_header() -> None:
    assert _errors("print(match p:\n1 => 2)\nprint(3)\n") == [(2, 1)]


@pytest.mark.parametrize(
    ("source", "places"),
    [
        ("fn f() -> None:\n    print([1, 2\n    let x = 3\nfn g() -> None:\n    let y = = 1\n", [(2, 16), (5, 13)]),
        ("fn f() -> None:\n    print(1\n    print(2)\nfn g() -> None:\n    let y = = 1\n", [(3, 5), (5, 13)]),
        ("let f = g(1,\n\n@log\nfn h() -> None:\n    let y = = 1\n", [(1, 13), (5, 13)]),
        ("print(match p:\n    1 => f(\n    return 2\nlet y = = 1\n", [(2, 12), (4, 9)]),
        ("print([1, 2\n", [(1, 12)]),
    ],
)
def test_an_unclosed_bracket_does_not_hide_the_rest_of_the_file(source: str, places: list[tuple[int, int]]) -> None:
    assert _errors(source) == places


def test_a_stray_or_wrong_closing_bracket_keeps_the_next_lines() -> None:
    assert _errors("print(1))\nprint((1])\nlet x = = 1\n") == [(1, 9), (2, 9), (3, 9)]


def test_a_dot_at_a_line_end_needs_a_name() -> None:
    assert _errors("print(a.\n1)\nlet x = = 1\n") == [(2, 1), (3, 9)]
    with pytest.raises(ExceptionGroup) as raised:
        _parse("let x = a.\nb\n")
    assert "Expected member name after '.'" in str(raised.value.exceptions[0])
