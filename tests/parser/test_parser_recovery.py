"""Parser error-recovery tests.

Parse errors are collected and reported together as an ``ExceptionGroup``
at the end of ``parse()`` (matching the lexer's contract). The parser
synchronizes to the next statement boundary and keeps parsing, so one
bad top-level statement does not lose the rest of the file. Errors
inside function bodies propagate to the top, and the body is dropped —
indentation-aware recovery is future work.
"""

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
    _, group = _parse("fn main() -> none:\n    let x: int32 = 1\n")
    assert group is None


def test_single_error_wrapped_in_exception_group() -> None:
    _, group = _parse("fn main() -> none:\n    let = 5\n")
    assert group is not None
    assert len(group.exceptions) == 1
    assert isinstance(group.exceptions[0], ParserError)


def test_multiple_errors_collected() -> None:
    src = "fn main() -> none:\n    let = 5\n    let = 6\n"
    _, group = _parse(src)
    assert group is not None
    assert len(group.exceptions) == 2
    assert all(isinstance(e, ParserError) for e in group.exceptions)


def test_statement_after_error_still_parsed() -> None:
    src = "fn main() -> none:\n    let = 5\n    let x: int32 = 1\n"
    parser, group = _parse(src)
    assert group is not None
    # Partial AST is still available and holds the valid statement.
    decls = find_all(parser.ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 1
    assert decls[0].value.name == "x"


def test_error_in_function_body_abandons_function() -> None:
    """Errors inside a function body propagate; the function is dropped
    and its following statements leak to top level. Block-level recovery
    (skipping only to next NEWLINE) is the MVP design (M15)."""
    src = "fn main() -> none:\n    let = 5\n    let x: int32 = 1\nfn other() -> none:\n    return\n"
    parser, group = _parse(src)
    assert group is not None
    # Function `main` itself is gone; `let x`, `fn other` survive.
    mains = find_all(parser.ast, ASTType.MAIN_DECLARATION)
    others = find_all(parser.ast, ASTType.FUNCTION_DECLARATION)
    assert len(mains) == 0
    assert len(others) == 1


def test_group_message() -> None:
    _, group = _parse("fn main() -> none:\n    1 +\n")
    assert group is not None
    assert "Parsing errors occurred" in str(group)
