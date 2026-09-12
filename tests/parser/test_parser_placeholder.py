"""Parser tests for the pipe placeholder token (§11.1).

Option A scope: the parser accepts ``TokenIdentifier.PLACEHOLDER`` wherever
``IDENTIFIER`` is expected. Pipe semantics (what ``|> _`` *means*) are the
§11.2/§11.3 work and are not covered here.
"""

from typing import Any, Callable

import pytest

from src.parser import ASTType

from conftest import find_all, find_first


def test_parser_let_declaration_with_placeholder_name(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """`let _ = 1` parses and records `_` as the declared name."""
    ast = parse("fn main() -> None:\n    let _ = 1\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 1
    assert decls[0].value.name == "_"


def test_parser_function_param_accepts_placeholder(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """A parameter named `_` parses and is stored with name `_`."""
    ast = parse("fn f(_: int32) -> int32:\n    return 1\n")
    fn = find_first(ast, ASTType.FUNCTION_DECLARATION)
    assert fn is not None
    params = fn.value.params
    assert len(params) == 1
    assert params[0].name == "_"


def test_parser_class_attribute_accepts_placeholder(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """`pub _: int32` inside a class parses as an attribute named `_`."""
    ast = parse("class P:\n    pub _: int32\n")
    cls = find_first(ast, ASTType.CLASS_DECLARATION)
    assert cls is not None
    attrs = [c for c in cls.children if getattr(c, "type", None) == ASTType.CLASS_ATTRIBUTE]
    assert len(attrs) == 1
    assert attrs[0].value.name == "_"


def test_parser_function_named_placeholder_parses(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """A function named `_` parses (callers address it by that name)."""
    ast = parse("fn _() -> None:\n    return None\n")
    fn = find_first(ast, ASTType.FUNCTION_DECLARATION)
    assert fn is not None
    assert fn.value.name == "_"


def test_parser_call_with_placeholder_argument(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """`print(_)` parses with the call arg present."""
    ast = parse("fn main() -> None:\n    print(_)\n")
    call = find_first(ast, ASTType.CALL_EXPRESSION)
    assert call is not None
    assert call.value == "print"


def test_parser_full_program_with_placeholders(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """Mixed program: bare `_` declarations and `_foo` identifiers coexist."""
    source = "fn discard(_: int32) -> None:\n    let _ = 42\n\nfn main() -> None:\n    let _ = 1\n    let _other = 2\n"
    ast = parse(source)

    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    names = {d.value.name for d in decls}
    assert "_" in names
    assert "_other" in names

    discard = find_first(ast, ASTType.FUNCTION_DECLARATION)
    assert discard is not None
    assert discard.value.params[0].name == "_"


@pytest.mark.parametrize(
    "bad_source",
    [
        "fn main() -> None:\n    let = 5\n",
        "fn main() -> None:\n    1 +\n",
    ],
)
def test_parser_placeholder_change_does_not_mask_existing_errors(
    parse: Callable[[str], dict[str, Any]],
    bad_source: str,
) -> None:
    """Sanity: existing malformed programs still raise; PLACEHOLDER acceptance
    must not swallow ParserError for genuinely broken input."""
    from src.parser.schema import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse(bad_source)
    assert any(isinstance(e, ParserError) for e in excinfo.value.exceptions)
