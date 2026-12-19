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
        ("fn all() -> None:\n    return", "Expected a name but got 'all'"),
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
