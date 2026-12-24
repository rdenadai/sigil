"""The block of a `match` or `handle` value ends its statement. See docs/examples/02-intermediate/14-match.sl."""

from __future__ import annotations

import pytest

from src.parser.schema import ASTType

VALUES = {
    "match": "let v = match c:\n        1 => 2\n        _ => 3\n",
    "operand": "let v = 1 + match c:\n        1 => 2\n        _ => 3\n",
    "nested": "let v = match c:\n        1 => 2\n        _ => match c:\n            _ => 3\n",
    "return": "return match c:\n        _ => 3\n",
    "assignment": "v := match c:\n        _ => 3\n",
    "handle": "let v = handle work():\n        effect Log.write(m) => resume None\n",
    "blank line": "let v = match c:\n        _ => 3\n\n    # c\n",
}
NEXT = {
    "[1, 2].append(3)": ASTType.CLASS_MEMBER_ACCESS,
    "[1].append(1)": ASTType.CLASS_MEMBER_ACCESS,
    "(a, b) := (b, a)": ASTType.DESTRUCTURING_ASSIGNMENT,
    "(1)": ASTType.INTEGER_LITERAL,
    "-c": ASTType.UNARY_EXPRESSION,
    "~c": ASTType.UNARY_EXPRESSION,
    "not c": ASTType.UNARY_EXPRESSION,
}


@pytest.mark.parametrize("value", VALUES.values(), ids=VALUES)
@pytest.mark.parametrize(("following", "kind"), NEXT.items(), ids=NEXT)
def test_the_line_after_a_block_value_is_a_statement(parse, value: str, following: str, kind: ASTType) -> None:
    body = parse(f"fn main() -> None:\n    {value}    {following}\n    print(c)\n")["body"][0].children

    assert [node.type for node in body[1:]] == [kind, ASTType.CALL_EXPRESSION]


@pytest.mark.parametrize("following", ["+ 1", "* 2", "|> f()", "?? 1", ".len()", "== 1"])
def test_an_operator_cannot_go_on_with_a_block_value(parse, following: str) -> None:
    with pytest.raises(ExceptionGroup) as failure:
        parse(f"fn main() -> None:\n    let v = match c:\n        _ => 3\n    {following}\n")

    assert "Unexpected token in expression" in str(failure.value.exceptions[0])


@pytest.mark.parametrize("pattern", ["(1, 2)", "-1"])
def test_an_arm_after_a_nested_match_starts_a_pattern(parse, pattern: str) -> None:
    source = (
        f"fn main() -> None:\n    let v = match c:\n        1 => match d:\n            _ => 3\n        {pattern} => 4\n"
    )
    value = parse(source)["body"][0].children[0].children[0]

    assert [arm.type for arm in value.children] == [ASTType.MATCH_ARM, ASTType.MATCH_ARM]


def test_a_bracket_around_a_block_value_goes_on(parse) -> None:
    source = "fn main() -> None:\n    let v = (match c:\n        _ => 3\n    ) + 1\n    print(v)\n"
    body = parse(source)["body"][0].children

    assert [node.type for node in body] == [ASTType.VARIABLE_DECLARATION, ASTType.CALL_EXPRESSION]
    assert body[0].children[0].type == ASTType.BINARY_EXPRESSION


@pytest.mark.parametrize("header", ["loop", "if", "for x in"])
@pytest.mark.parametrize("value", ["match c:\n        _ => d", "handle f():\n        effect E.op() => resume 1"])
def test_a_colon_after_a_block_value_ends_the_header(parse, header: str, value: str) -> None:
    body = parse(f"fn main() -> None:\n    {header} {value}\n    :\n        print(c)\n    print(d)\n")["body"][0].children

    assert len(body) == 2
