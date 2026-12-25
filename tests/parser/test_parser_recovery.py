"""Parser error-recovery tests.

Parse errors are collected and reported together as an ``ExceptionGroup``
at the end of ``parse()`` (matching the lexer's contract). The parser
synchronizes to the next statement boundary and keeps parsing, so one
bad top-level statement does not lose the rest of the file. Errors
inside function bodies are skipped past their own statement boundary;
the surrounding function is preserved so siblings stay in scope.
"""

import pytest

from conftest import find_all
from src.lexer import Lexer
from src.parser import ASTType, Parser
from src.parser.schema import ParserError


def _parse(src: str) -> tuple[Parser, ExceptionGroup | None]:
    """Run the parser, returning (parser, raised group or None)."""
    tokens = Lexer(filename="recovery.sigil", lines=src.splitlines()).tokenize()
    parser = Parser(tokens)
    try:
        parser.parse()
    except ExceptionGroup as group:
        return parser, group
    return parser, None


def test_valid_program_raises_no_group() -> None:
    _, group = _parse("fn main() -> None:\n    let x: int32 = 1\n")
    assert group is None


def test_top_level_function_after_main_stays_outside_main() -> None:
    source = """\
# Comments and layout

# Indentation-based blocks use four spaces per level.
fn main() -> None:
    # Line comments start with `#` and run to end of line.
    let greeting: string = 'hello'
    if greeting == 'hello':
        print(greeting)

# A blank line separates top-level declarations.
fn other() -> None:
    return
"""
    parser, group = _parse(source)

    assert group is None
    assert [node.type for node in parser.ast["body"]] == [ASTType.MAIN_DECLARATION, ASTType.FUNCTION_DECLARATION]
    assert parser.ast["body"][1].value.name == "other"
    assert all(getattr(child.value, "name", None) != "other" for child in parser.ast["body"][0].children)


def test_single_error_wrapped_in_exception_group() -> None:
    _, group = _parse("fn main() -> None:\n    let = 5\n")
    assert group is not None
    assert len(group.exceptions) == 1
    assert isinstance(group.exceptions[0], ParserError)


def test_multiple_errors_collected() -> None:
    src = "fn main() -> None:\n    let = 5\n    let = 6\n"
    _, group = _parse(src)
    assert group is not None
    assert len(group.exceptions) == 2
    assert all(isinstance(e, ParserError) for e in group.exceptions)


def test_statement_after_error_still_parsed() -> None:
    src = "fn main() -> None:\n    let = 5\n    let x: int32 = 1\n"
    parser, group = _parse(src)
    assert group is not None
    # Partial AST is still available and holds the valid statement.
    decls = find_all(parser.ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 1
    assert decls[0].value.name == "x"


def test_error_in_function_body_keeps_function_with_siblings() -> None:
    """Errors inside a function body skip the bad statement; the function
    itself survives and following statements stay in scope."""
    src = "fn main() -> None:\n    let = 5\n    let x: int32 = 1\nfn other() -> None:\n    return\n"
    parser, group = _parse(src)
    assert group is not None
    # Function `main` survives; `let x` is a sibling inside `main` (not top level).
    # `fn other` is the next top-level sibling.
    mains = find_all(parser.ast, ASTType.MAIN_DECLARATION)
    others = find_all(parser.ast, ASTType.FUNCTION_DECLARATION)
    assert len(mains) == 1
    assert len(others) == 1
    main_body_names = [getattr(c.value, "name", "") for c in mains[0].children]
    assert "x" in main_body_names


def test_group_message() -> None:
    _, group = _parse("fn main() -> None:\n    1 +\n")
    assert group is not None
    assert "Parsing errors occurred" in str(group)


def test_nested_bad_block_header_does_not_leak() -> None:
    """A malformed nested block header (e.g. `if true` missing `:`) must
    not leak the indented body into the enclosing block. `hidden`
    is consumed with the malformed `if`; `ok` stays inside `main`."""
    src = "fn main() -> None:\n    if true\n        let hidden: int32 = 1\n    let ok: int32 = 2\n"
    parser, group = _parse(src)
    assert group is not None
    mains = find_all(parser.ast, ASTType.MAIN_DECLARATION)
    assert len(mains) == 1
    main_body_names = [getattr(c.value, "name", "") for c in mains[0].children]
    assert "ok" in main_body_names
    assert "hidden" not in main_body_names


def test_nested_bad_loop_header_does_not_leak() -> None:
    """Same contract as ``test_nested_bad_block_header_does_not_leak``
    but for ``loop:``."""
    src = "fn main() -> None:\n    loop\n        let hidden: int32 = 1\n    let ok: int32 = 2\n"
    parser, group = _parse(src)
    assert group is not None
    mains = find_all(parser.ast, ASTType.MAIN_DECLARATION)
    assert len(mains) == 1
    main_body_names = [getattr(c.value, "name", "") for c in mains[0].children]
    assert "ok" in main_body_names
    assert "hidden" not in main_body_names


def test_valid_nested_block_keeps_siblings() -> None:
    """A well-formed ``if:`` block keeps siblings inside the enclosing function."""
    parser, group = _parse("fn main() -> None:\n    if true:\n        let nested: int32 = 1\n    let ok: int32 = 2\n")
    assert group is None
    mains = find_all(parser.ast, ASTType.MAIN_DECLARATION)
    assert len(mains) == 1
    main_body_names = [getattr(c.value, "name", "") for c in mains[0].children]
    # The conditional statement has no ``name`` attribute; the sibling ``ok`` does.
    assert main_body_names.count("ok") == 1


def test_function_without_indented_body_keeps_next_function() -> None:
    parser, group = _parse("fn broken():\n    # Missing body\n\nfn sibling():\n    return\n")

    assert group is not None
    assert len(group.exceptions) == 1
    assert "an indented block" in str(group.exceptions[0])
    assert [node.value.name for node in parser.ast["body"]] == ["sibling"]


@pytest.mark.parametrize(
    "header",
    ["if true:", "loop:", "for item in items:", "try:", "if true:\n        return\n    else:", "fn nested():"],
)
def test_nested_block_without_indent_keeps_sibling_statements(header: str) -> None:
    parser, group = _parse(f"fn main():\n    {header}\n    call()\n    let kept = 1\nfn sibling():\n    return\n")

    assert group is not None
    assert len(group.exceptions) == 1
    assert "an indented block" in str(group.exceptions[0])
    main, sibling = parser.ast["body"]
    assert sibling.value.name == "sibling"
    assert [node.type for node in main.children] == [ASTType.CALL_EXPRESSION, ASTType.VARIABLE_DECLARATION]


def test_nested_block_without_indent_preserves_enclosing_dedent() -> None:
    parser, group = _parse("fn main():\n    if true:\nfn sibling():\n    return\n")

    assert group is not None
    assert len(group.exceptions) == 1
    assert "an indented block" in str(group.exceptions[0])
    main, sibling = parser.ast["body"]
    assert main.children == []
    assert sibling.value.name == "sibling"


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("fn all() -> None:\n    return", "Expected a name but got 'all', a reserved word: choose another name"),
        ("let set = 1", "Expected a name but got 'set', a reserved word: choose another name"),
        ("let string = 'a'", "Expected a name but got 'string', a reserved word: choose another name"),
        ("enum Kind:\n    None\n    Some", "Expected a name but got 'None', a reserved word: choose another name"),
        ("enum Kind:\n    fn show() -> None:\n        return", "Expected a name but got 'fn'"),
        ("class Bag:\n    fn 'all'(self) -> None:\n        return", "Expected a name but got 'all'"),
        ("class Bag:\n    fn self(self) -> None:\n        return", "Expected a name but got 'self'"),
        ("let x: list[] = 3", "Expected a type but got ']'"),
        ("fn f() -> int32\n    return 1", "Expected ':' but got a new line"),
        ("effect E:\n    let x = 3", "Expected 'fn' but got 'let'"),
        ("fn main() -> None:\nprint(1)", "Expected an indented block but got 'print'"),
    ],
)
def test_unexpected_tokens_are_named_as_written(source: str, message: str) -> None:
    parser = Parser(Lexer("tokens.sl", source.splitlines()).tokenize())
    with pytest.raises(ExceptionGroup) as raised:
        parser.parse()
    assert raised.value.exceptions[0].message == message


SPAWN_HELP = "To call 'spawn', put its arguments in parentheses: `spawn(...)`"
ONE_PER_LINE = "Write each statement on its own line"


@pytest.mark.parametrize(
    ("line", "column", "help_text"),
    [
        ("let x = 1 print(2)", 15, ONE_PER_LINE),
        ("let t = spawn double(4)", 19, SPAWN_HELP),
        ("print(1); print(2)", 13, ONE_PER_LINE),
        ("print(1))", 13, "This ')' has no opening bracket"),
        ("return 1 2", 14, ONE_PER_LINE),
        ("return 1, 2", 13, "A tuple needs parentheses: `(first, second)`"),
        ("break continue", 11, ONE_PER_LINE),
        ("while x < 3:", 11, "'while' does not start a block"),
    ],
)
def test_text_after_a_statement_is_an_error(line: str, column: int, help_text: str) -> None:
    _, group = _parse(f"fn main() -> None:\n    {line}\n    print(3)\n")

    assert group is not None
    [error] = group.exceptions
    assert isinstance(error, ParserError)
    assert (error.code, error.line, error.column, error.help) == ("E0388", 2, column, help_text)


@pytest.mark.parametrize(
    "source",
    [
        "let x = 1 let y = 2\n",
        "import std.files.io as io import std.files.fs\n",
        "class Box:\n    x: int32 = 1 y: int32 = 2\n",
        "fn main() -> None:\n    match 1:\n        _ => print(1) print(2)\n",
        "let f = lambda x: int32 => x f(1)\n",
        "while ready:\n    match 1:\n        1 => 2\n",
    ],
)
def test_every_place_that_holds_a_line_rejects_a_second_statement(source: str) -> None:
    _, group = _parse(source)

    assert group is not None
    assert [error.code for error in group.exceptions if isinstance(error, ParserError)] == ["E0388"]


@pytest.mark.parametrize(
    "source",
    [
        "let x = 1  # comment\nprint(x)",
        "let f = lambda x: int32 => match x:\n    1 => 2\n    _ => 3\nprint(f(1))\n",
        "let xs = [\n    1,\n    2,\n]\nprint(xs)\n",
        "let y = match 1:\n    1 => match 2:\n        _ => 3\n    _ => 4\nprint(y)\n",
        "let z = true ?\n    1 :\n    2\nprint(z)\n",
        "fn main() -> None:\n    if true:\n        print(1)",
        "@log\nfn f() -> None:\n    print(1)\nprint(2)\n",
    ],
)
def test_a_statement_may_end_with_a_block_or_the_file(source: str) -> None:
    parser, group = _parse(source)

    assert group is None
    assert parser.ast["body"]


def test_bare_assert_is_reported_at_its_position() -> None:
    _, group = _parse("fn main() -> None:\n    assert\n")

    assert group is not None
    [error] = group.exceptions
    assert isinstance(error, ParserError)
    assert (error.line, error.column) == (2, 5)


@pytest.mark.parametrize(
    "source",
    [
        "let u: Union",
        "let x: Union(float64, int64] = 3\nprint(x)\n",
        "fn f(a: Union) -> None:\n    return\n",
        "fn f() -> Union:\n    return\n",
        "class A:\n    x: Union\n",
        "record R:\n    x: Union = 1\n",
        "let f = lambda a: Union => a\n",
    ],
)
def test_union_without_members_is_a_parser_error(source: str) -> None:
    # docs/examples/03-advanced/15e-union-members.sl
    _, group = _parse(source)

    assert group is not None
    error = group.exceptions[0]
    assert isinstance(error, ParserError)
    assert error.message == "'Union' needs its member types"
    line = source.splitlines()[(error.line or 1) - 1]
    assert line[(error.column or 1) - 1 :].startswith("Union")
