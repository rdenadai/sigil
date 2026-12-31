"""The formatter rewrites layout and spacing only: every example keeps its tokens and comments."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.formatter import FormatError, format_source, layout
from src.lexer import Lexer, TokenIndentation
from src.parser import ParserError
from tests.test_examples import EXAMPLES_DIR, NATIVE_SYNTAX, RESERVED_FEATURES


def tokens(source: str) -> list[tuple[str, str]]:
    found = Lexer("test.sl", source.splitlines()).tokenize()
    return [
        (token.type, "" if token.type == TokenIndentation.INDENT else token.value)
        for token in found
        if token.type != TokenIndentation.NEWLINE
    ]


def fmt(source: str) -> str:
    return format_source(source, "test.sl")


EXAMPLES = sorted(EXAMPLES_DIR.rglob("*.sl"))


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.relative_to(EXAMPLES_DIR).as_posix())
def test_examples_keep_their_tokens_and_format_idempotently(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    if path.relative_to(EXAMPLES_DIR).as_posix() in RESERVED_FEATURES.keys() | NATIVE_SYNTAX:
        with pytest.raises(ExceptionGroup):
            fmt(source)
        return
    formatted = fmt(source)
    assert tokens(formatted) == tokens(source)
    # Only whitespace changes, so comments and string contents survive.
    assert "".join(formatted.split()) == "".join(source.split())
    assert fmt(formatted) == formatted


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            "fn main() -> None:\n  if true:\n        print(1)\n",
            "fn main() -> None:\n    if true:\n        print(1)\n",
            id="four-space-indentation",
        ),
        pytest.param("a.match (r\"it's \\d\")\n", "a.match(r\"it's \\d\")\n", id="raw-strings"),
        pytest.param("let x:int32=a+b*c\n", "let x: int32 = a + b * c\n", id="binary-operators-and-annotations"),
        pytest.param("let y = f(1 ,2,3)\n", "let y = f(1, 2, 3)\n", id="commas"),
        pytest.param("let a=m![ [1,2],[3 , -4] ]\n", "let a = m![[1, 2], [3, -4]]\n", id="matrix-literal"),
        pytest.param(
            "let v = comptime   f( 1 )+comptime (a+b)\n", "let v = comptime f(1) + comptime (a + b)\n", id="comptime"
        ),
        pytest.param("let z = -x\nlet w = f(-1, a - -b)\n", "let z = -x\nlet w = f(-1, a - -b)\n", id="unary-minus"),
        pytest.param("let r = x>0 ? 1:2\n", "let r = x > 0 ? 1 : 2\n", id="ternary-colon"),
        pytest.param("let m = {a : 1}\n", "let m = {a: 1}\n", id="map-colon"),
        pytest.param("print (m . size( ))\n", "print(m.size())\n", id="calls-and-members"),
        pytest.param("let p = add(a=1, b = 2)\n", "let p = add(a=1, b = 2)\n", id="named-arguments-keep-their-style"),
        pytest.param("for i in 0..=3:\n    pass\n", "for i in 0..=3:\n    pass\n", id="ranges-keep-their-style"),
        pytest.param("let s = 'a  ,b'   \n", "let s = 'a  ,b'\n", id="strings-untouched-trailing-space-removed"),
        pytest.param("let t = `{a+b}  x`\n", "let t = `{a+b}  x`\n", id="templates-untouched"),
        pytest.param("let x = 1", "let x = 1\n", id="final-newline"),
        pytest.param("let x = 1\r\nlet y = 2\r\n", "let x = 1\nlet y = 2\n", id="line-endings"),
        pytest.param("", "", id="empty-file"),
        pytest.param(
            "pure  fn f(g:Callable[int32,int32]&{})->int32 :\n  return g(1)\n",
            "pure fn f(g: Callable[int32, int32] & {}) -> int32:\n    return g(1)\n",
            id="pure-function",
        ),
        (
            "fn f(x: int32) -> int32:\n    requires (x+1)>0,'x'\n    ensures   -x<result\n    return x\n",
            "fn f(x: int32) -> int32:\n    requires (x + 1) > 0, 'x'\n    ensures -x < result\n    return x\n",
        ),
        (
            "fn f() -> None:\n    loop i<3:\n        invariant (i+1)>0,'x'\n        decreases   -(i)\n        i+=1\n",
            "fn f() -> None:\n    loop i < 3:\n        invariant (i + 1) > 0, 'x'\n        decreases -(i)\n        i += 1\n",
        ),
        pytest.param(
            "type  Names=list[ string ]\nexport type Id=Union[int32,string]\n",
            "type Names = list[string]\nexport type Id = Union[int32, string]\n",
            id="type-alias",
        ),
        pytest.param(
            "type  A=int32 where (value%2)==0\nexport type B=int32 where  -value<3\n",
            "type A = int32 where (value % 2) == 0\nexport type B = int32 where -value < 3\n",
            id="refinement-type",
        ),
    ],
)
def test_spacing_and_layout_rules(source: str, expected: str) -> None:
    assert fmt(source) == expected
    assert fmt(expected) == expected


def test_blank_lines_are_capped_at_two_between_top_level_items_and_one_inside_blocks() -> None:
    source = "\n\nlet a = 1\n\n\n\n\nfn f() -> None:\n    let b = 1\n\n\n\n    let c = 2\n\n\n"
    expected = "let a = 1\n\n\nfn f() -> None:\n    let b = 1\n\n    let c = 2\n"
    assert fmt(source) == expected


def test_comments_stay_on_their_lines_and_follow_the_block_indentation() -> None:
    source = (
        "  # header\n"
        "fn f() -> None:\n"
        "      # first\n"
        "      let x = 1     # trailing\n"
        "      if x > 0:\n"
        "            print(x)\n"
        "            # still in the if\n"
        "      # after the if\n"
        "# top level\n"
    )
    expected = (
        "# header\n"
        "fn f() -> None:\n"
        "    # first\n"
        "    let x = 1  # trailing\n"
        "    if x > 0:\n"
        "        print(x)\n"
        "        # still in the if\n"
        "    # after the if\n"
        "# top level\n"
    )
    assert fmt(source) == expected
    assert fmt(expected) == expected


def test_opt_out_region_keeps_its_lines_as_written() -> None:
    source = "fn f() -> None:\n  # sigil-fmt: off\n  let grid = [1,  2,   3]\n  # sigil-fmt: on\n  let y = [1,2]\n"
    expected = (
        "fn f() -> None:\n    # sigil-fmt: off\n    let grid = [1,  2,   3]\n    # sigil-fmt: on\n    let y = [1, 2]\n"
    )
    assert fmt(source) == expected


def test_a_space_that_keeps_two_tokens_apart_stays() -> None:
    # Without its space, `- -x` would lex as `--x`.
    assert fmt("let y = (- -x)\n") == "let y = (- -x)\n"


def test_parse_errors_raise_and_format_nothing() -> None:
    with pytest.raises(ExceptionGroup) as raised:
        fmt("fn f(:\n")
    assert all(isinstance(error, ParserError) for error in raised.value.exceptions)
    with pytest.raises(ExceptionGroup):
        fmt("let s = 'open\n")


def test_a_result_with_other_tokens_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(layout, "_code", lambda line, line_tokens: "let x = 2")
    with pytest.raises(FormatError):
        fmt("let x = 1\n")


def test_bracket_lines_keep_their_relative_depth_and_never_start_left_of_the_statement() -> None:
    # docs/examples/01-basics/01-comments-and-layout.sl
    source = (
        "fn f(\n  a: int32,\n     b: int32,\n  c: int32) -> None:\n  print([\n1,\n      2,\n        # note\n        3\n])\n"
        "  print([\n   match a:\n         1 => g(\n              2)\n         _ => 3\n   ,4])\n  print(5)\n"
    )
    formatted = (
        "fn f(\n    a: int32,\n        b: int32,\n    c: int32) -> None:\n    print([\n    1,\n        2,\n"
        "            # note\n            3\n    ])\n"
        "    print([\n        match a:\n            1 => g(\n                2)\n            _ => 3\n        , 4])\n"
        "    print(5)\n"
    )
    assert format_source(source) == formatted
    assert format_source(formatted) == formatted


@pytest.mark.parametrize(
    ("source", "formatted"),
    [
        (
            "print(max(match 1:\n            1 => 2\n            _ => 3\n        , 4))\n",
            "print(max(match 1:\n    1 => 2\n    _ => 3\n, 4))\n",
        ),
        (
            "print(g(match a:\n    _ => 1), match b:\n        _ => 2)\n",
            "print(g(match a:\n    _ => 1), match b:\n        _ => 2)\n",
        ),
        (
            "print([\n   match a:\n      _ => match b:\n          _ => 1\n    , 2,\n         3])\n",
            "print([\n    match a:\n        _ => match b:\n            _ => 1\n    , 2,\n        3])\n",
        ),
    ],
)
def test_lines_around_a_block_in_brackets_keep_its_limits(source: str, formatted: str) -> None:
    # docs/examples/02-intermediate/14-match.sl
    assert format_source(source) == formatted
    assert format_source(formatted) == formatted


@pytest.mark.parametrize("operator", ["+", "-", "*", "**"])
@pytest.mark.parametrize("left", ["a", "f(1)", "`a`", "2"])
def test_an_operator_that_starts_a_bracket_line_stays_binary(operator: str, left: str) -> None:
    # docs/examples/01-basics/04-operators.sl
    source = f"let x = (\n    {left}\n    {operator} b,\n    -b,\n    f(\n        g(-c,\n            d=1), e=2,\n        h=3))\n-x\n"
    assert format_source(source) == source
