"""Only a header that ends with `:` opens a block (docs/examples/01-basics/01-comments-and-layout.sl)."""

import pytest

from src.lexer import Lexer
from src.parser import Parser
from src.parser.schema import ParserError


def _errors(source: str) -> list[tuple[str | None, int | None, int | None]]:
    lines = source.splitlines()
    try:
        Parser(Lexer("layout.sl", lines).tokenize(), lines).parse()
    except ExceptionGroup as group:
        errors = [error for error in group.exceptions if isinstance(error, ParserError)]
        return [(error.code, error.line, error.column) for error in errors]
    return []


@pytest.mark.parametrize(
    ("source", "line", "column"),
    [
        ("fn main() -> None:\n    let x = 1\n        print(x)\n    print(2)\n", 3, 9),
        ("let x = 1\n    print(x)\n", 2, 5),
        ("    print(1)\nprint(2)\n", 1, 5),
        ("let x = 1\n\n# comment\n      # deeper comment\n    print(x)\n", 5, 5),
        ("import a\n    import b\n", 2, 5),
        ("if a:\n    print(1)\nelse:\n    print(2)\n        print(3)\n", 5, 9),
        ("if a:\n    print(1)\n        else:\n    print(2)\n", 3, 9),
        ("test 'a':\n    assert true\n        assert false\n", 3, 9),
        ("unsafe:\n    print(1)\n        print(2)\n", 3, 9),
        ("extern 'C' fn a() -> int32\n    extern 'C' fn b() -> int32\n", 2, 5),
        ("@log\n    fn f() -> None:\n        print(1)\n        print(2)\nprint(3)\n", 2, 5),
        ("fn main() -> None:\n    @log\n        fn f() -> None:\n            print(1)\n    f()\n", 3, 9),
        ("class A:\n    x: int32 = 1\n        y: int32 = 2\n    fn m(self) -> None:\n        print(1)\n", 3, 9),
        ("class A:\n    fn m(self) -> None:\n        print(1)\n            print(2)\n    x: int32 = 1\n", 4, 13),
        ("record P:\n    x: int32\n        y: int32\n    z: int32\n", 3, 9),
        ("protocol P:\n    fn a(self) -> int32\n        fn b(self) -> int32\n    x: int32\n", 3, 9),
        ("protocol P:\n    fn a(self) -> int32:\n        ...\n            ...\n    x: int32\n", 4, 13),
        ("effect E:\n    fn a() -> int32:\n        ...\n            fn b() -> int32:\n", 4, 13),
        ("match a:\n    1 => print(1)\n        2 => print(2)\n    _ => print(3)\n", 3, 9),
        ("handle f():\n    effect E.a() => resume 1\n        effect E.b() => resume 2\nprint(1)\n", 3, 9),
        # The lines of a bracket or a ternary are free, but the next statement is not one of them.
        ("fn main() -> None:\n    let a = [\n        1,\n        2]\n        print(a)\n    print(3)\n", 5, 9),
        ("fn main() -> None:\n    let a = b ?\n        1 :\n        2\n        print(a)\n    print(3)\n", 5, 9),
        ("match a:\n    1 => print([\n        1])\n        2 => print(2)\n    _ => print(3)\n", 4, 9),
    ],
)
def test_a_deeper_line_without_a_block_is_one_error(source: str, line: int, column: int) -> None:
    assert _errors(source) == [("E0389", line, column)]


def test_each_group_of_deeper_lines_is_reported_once() -> None:
    source = (
        "fn main() -> None:\n"
        "    let x = 1\n"
        "        print(x)\n"
        "            print(2)\n"
        "        print(3)\n"
        "    print(4)\n"
        "        print(5)\n"
        "print(6)\n"
    )

    assert _errors(source) == [("E0389", 3, 9), ("E0389", 7, 9)]


@pytest.mark.parametrize(
    ("source", "line"),
    [
        ("fn main() -> None\n    print(1)\n        print(2)\n    print(3)\nprint(4)\n", 1),
        ("fn main() -> None:\n    let x = = 3\n        print(2)\n        print(3)\n    print(4)\n", 2),
        ("fn main() -> None:\n    while x < 3:\n        print(2)\n        print(3)\n    print(4)\n", 2),
        ("fn main() -> None:\n    if x\n        print(1)\n            print(2)\n    print(4)\n", 2),
    ],
)
def test_the_lines_below_a_malformed_header_are_not_reported(source: str, line: int) -> None:
    assert [error[1] for error in _errors(source)] == [line]


@pytest.mark.parametrize(
    "source",
    [
        "fn main() -> None:\n    # a\n        # b\n    print(1)\n\n      # c\n    print(2)\n        # d\n",
        "let p = P {\n    x: 1,\n      y: 2,\n}\nlet m = {\n  1: 2,\n      3: 4\n  }\nprint(p)\n",
        "let a = [\n    [1,\n        2],\n    [3]]\nprint(a)\n",
        "let a = b ?\n    1 :\n        2\nprint(a)\n",
        "let y = [\n    match p:\n        1 => 2\n        _ => 3\n]\nprint(y)\n",
        "print(match p:\n        1 => 2\n        _ => 3\n)\nprint(1)\n",
        "if a:\n        print(1)\nelse:\n  print(2)\n",
        "class A:\n  x: list[int32] = [\n      1]\n  y: int32 = 2\n",
        "record R:\n    x: list[int32] = [\n        1]\n    y: int32 = 2\n",
        "match a:\n    1 => print([\n        1])\n    _ => print(3)\n",
    ],
)
def test_continuation_lines_and_comments_may_start_anywhere(source: str) -> None:
    assert _errors(source) == []


@pytest.mark.parametrize("gap", ["\n", "    # note\n", "# note\n\n        # note\n"])
@pytest.mark.parametrize(
    ("header", "line"),
    [
        ("fn f() -> None:", "print(1)"),
        ("class A:", "x: int32 = 1"),
        ("record R:", "x: int32"),
        ("protocol P:", "fn a(self) -> int32"),
        ("effect E:", "fn a() -> int32:\n        ..."),
        ("handle f():", "effect E.a() => resume 1"),
        ("match a:", "_ => 1"),
        ("print(match a:", "_ => 1)"),
        ("if a:", "print(1)"),
        ("try:", "print(1)\nfinally:\n    print(2)"),
    ],
)
def test_a_block_may_start_with_blank_and_comment_lines(header: str, line: str, gap: str) -> None:
    assert _errors(f"{header}\n{gap}    {line}\nprint(3)\n") == []


@pytest.mark.parametrize(
    ("source", "line"),
    [
        ("fn main() -> None:\nprint(1)\n    print(2)\n    print(3)\nprint(4)\n", 2),
        ("fn f() -> None:\n    if a:\n    print(1)\n        print(2)\n    else:\n        print(3)\n    print(4)\n", 3),
        (
            "class A:\n    fn a(self) -> None:\n    print(1)\n        print(2)\n    fn b(self) -> None:\n        return\n",
            3,
        ),
        ("class A:\nx: int32 = 1\n    fn b(self) -> None:\n        return\nclass B:\n    y: int32 = 1\n", 2),
        ("record R:\nx: int32\n    y: int32\nrecord S:\n    x: int32\n", 2),
        ("protocol P:\nx: int32\n    fn b(self) -> int32\nprint(4)\n", 2),
        ("effect E:\nfn a() -> int32\n    fn b() -> int32:\n        ...\nprint(4)\n", 2),
        ("fn f() -> None:\n    match a:\n    1 => 2\n        _ => 3\n    print(4)\n", 3),
        ("handle g():\neffect E.a() => resume 1\n    effect E.b() => resume 2\nprint(4)\n", 2),
        # The next declaration has a body of its own.
        ("fn a() -> None:\nfn b() -> None:\n    print(1)\nprint(2)\n", 2),
        ("class A:\nclass B:\n    fn b(self) -> None:\n        print(1)\n", 2),
        ("fn a() -> None:\n", 1),
    ],
)
def test_a_missing_or_misplaced_block_is_one_error(source: str, line: int) -> None:
    errors = _errors(source)

    assert len(errors) == 1, errors
    assert errors[0][1] == line


@pytest.mark.parametrize("gap", ["\n", "# note\n", "\n        # note\n\n"])
@pytest.mark.parametrize(
    "source",
    [
        "@log\n{gap}fn f() -> None:\n    print(1)\n",
        "@log\n{gap}@trace\n{gap}async fn f() -> None:\n    print(1)\n",
        "@repr(C)\n{gap}export record R:\n    x: int32\n",
        "@log\n{gap}class A:\n    x: int32 = 1\n{gap}    fn f(self) -> None:\n        print(1)\n",
        "fn g() -> None:\n    @log\n{gap}    fn f() -> None:\n        print(1)\n    f()\n",
    ],
)
def test_comments_may_follow_a_decorator(source: str, gap: str) -> None:
    # docs/examples/02-intermediate/13-decorators.sl
    assert _errors(source.format(gap=gap)) == []


def test_a_decorator_still_needs_a_declaration() -> None:
    assert _errors("@log\n# note\n") == [(None, 1, 1)]
    assert _errors("@log\n\n    fn f() -> None:\n        print(1)\n") == [("E0389", 3, 5)]
