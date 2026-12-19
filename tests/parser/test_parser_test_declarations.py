"""Parser coverage for `test` declarations and assertion source text.

Coverage program: docs/examples/02-intermediate/20-tests.sl
"""

import pytest

from src.lexer import Lexer
from src.parser import ASTType, Parser


def _parse_with_source(source: str) -> dict:
    lines = source.splitlines()
    return Parser(Lexer(filename="test.sl", lines=lines).tokenize(), lines).parse()


def test_test_declaration_wraps_a_function_body(parse) -> None:
    ast = parse("test 'addition works':\n    assert 1 + 1 == 2\n")
    node = ast["body"][0]
    assert node.type == ASTType.TEST_DECLARATION
    assert node.value == "addition works"
    function = node.children[0]
    assert function.type == ASTType.FUNCTION_DECLARATION
    assert function.value.params == []
    assert [child.type for child in function.children] == [ASTType.ASSERT_STATEMENT]


def test_test_stays_an_identifier_without_a_string_literal(parse) -> None:
    ast = parse("fn test() -> int32:\n    return 1\n\nfn main():\n    let test2 = test()\n    print(test2)\n")
    assert [node.type for node in ast["body"]] == [ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION]
    assert ast["body"][0].value.name == "test"


def test_nested_test_declaration_is_rejected(parse) -> None:
    with pytest.raises(ExceptionGroup) as error:
        parse("fn main():\n    test 'inner':\n        pass\n")
    assert any("only allowed at module top level" in str(item) for item in error.value.exceptions)


def test_assertions_keep_their_source_text() -> None:
    ast = _parse_with_source("test 'text':\n    assert 1 +  2 == 3\n    assert_eq(f(1, 'x'), 2)  # note\n")
    assert_statement, call = ast["body"][0].children[0].children
    assert assert_statement.metadata["source_text"] == "assert 1 +  2 == 3"
    assert call.metadata["source_text"] == "assert_eq(f(1, 'x'), 2)"


def test_source_text_is_absent_without_source_lines(parse) -> None:
    ast = parse("fn main():\n    assert true\n")
    assert "source_text" not in ast["body"][0].children[0].metadata


def test_assert_matches_reads_its_second_argument_as_a_pattern() -> None:
    ast = _parse_with_source("test 'm':\n    assert_matches(f(1), Ok(n: int32) or Err(_))\n")
    call = ast["body"][0].children[0].children[0]
    assert call.type == ASTType.CALL_EXPRESSION
    assert call.value == "assert_matches"
    assert [child.type for child in call.children] == [ASTType.CALL_EXPRESSION]
    assert call.metadata["assert_pattern"].type == ASTType.OR_PATTERN
    assert call.metadata["pattern_text"] == "Ok(n: int32) or Err(_)"
    assert call.metadata["source_text"] == "assert_matches(f(1), Ok(n: int32) or Err(_))"


@pytest.mark.parametrize(
    ("call", "pattern"),
    [
        ("assert_matches(xs, [1, ...rest])", ASTType.LIST_PATTERN),
        ("assert_matches(p, Point { x: 1, ..._ })", ASTType.STRUCT_PATTERN),
        ("assert_matches(n, 1..10)", ASTType.RANGE_PATTERN),
        ("assert_matches(pair, (_, 'a') as both)", ASTType.BINDING_PATTERN),
    ],
)
def test_assert_matches_accepts_every_match_pattern(parse, call: str, pattern: ASTType) -> None:
    ast = parse(f"fn main():\n    {call}\n")
    assert ast["body"][0].children[0].metadata["assert_pattern"].type == pattern


@pytest.mark.parametrize(
    ("call", "message"),
    [
        ("assert_matches(x)", "assert_matches expects a value and a pattern"),
        ("assert_matches(x, y if y)", "assert_matches takes no match guard"),
        ("assert_matches(x, 1, 2)", "Expected ')' but got"),
    ],
)
def test_assert_matches_rejects_other_shapes(parse, call: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        parse(f"fn main():\n    {call}\n")
    assert any(message in str(item) for item in error.value.exceptions)
