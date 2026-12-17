"""Parser coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from conftest import find_first
from src.parser import ASTType


def test_tuple_rest_declaration_parses(parse):
    parse("""
fn main() -> None:
    let (first, ...rest) = (1, 2, 3)
""")


@pytest.mark.parametrize(("subject", "pattern"), [("(1, 2)", "(head, ...tail)"), ("[1, 2]", "[...tail]")])
def test_aliased_final_rest_pattern_parses(parse, subject, pattern):
    parse(f"""fn main() -> None:
    match {subject}:
        {pattern} as whole => print(whole)
""")


def test_call_tuple_spread_parses_in_source_order(parse):
    ast = parse("fn main() -> None:\n    combine(1, ...values, last=4)\n")
    call = find_first(ast, ASTType.CALL_EXPRESSION)
    assert call is not None
    assert [argument.type for argument in call.children] == [
        ASTType.INTEGER_LITERAL,
        ASTType.SPREAD_EXPRESSION,
        ASTType.NAMED_ARGUMENT,
    ]
    assert call.children[1].children[0].value == "values"


@pytest.mark.parametrize("source", ["fn main() -> None:\n    print(...)\n", "fn main() -> None:\n    let x = [...]\n"])
def test_bare_ellipsis_remains_an_expression(parse, source):
    ast = parse(source)
    assert find_first(ast, ASTType.ELLIPSIS_LITERAL) is not None


@pytest.mark.parametrize("template", ["print(... {} ...)", "[... {} ...]"])
@pytest.mark.parametrize("operator", ["==", "!=", "<", "<=", ">", ">="])
def test_ellipsis_comparison_is_not_spread(parse, template, operator):
    expression = template.format(operator)
    ast = parse(f"fn main() -> None:\n    {expression}\n")
    assert find_first(ast, ASTType.ELLIPSIS_LITERAL) is not None


@pytest.mark.parametrize("expression", ["print(... is ...)", "[... is ...]", "print(... in [...])", "[... in [...]]"])
def test_ellipsis_keyword_comparison_is_not_spread(parse, expression):
    ast = parse(f"fn main() -> None:\n    {expression}\n")
    assert find_first(ast, ASTType.ELLIPSIS_LITERAL) is not None


@pytest.mark.parametrize("expression", ["print(... |> describe)", "[... |> describe]"])
def test_ellipsis_pipe_is_not_spread(parse, expression):
    ast = parse(f"fn main() -> None:\n    {expression}\n")
    assert find_first(ast, ASTType.PIPE_EXPRESSION) is not None


def test_coalesce_precedence_and_right_associativity(parse):
    ast = parse("fn main() -> None:\n    let result = first ?? second ?? 2 == 2 and true\n")
    logical = find_first(ast, ASTType.LOGICAL_EXPRESSION)
    assert logical is not None
    coalesce = logical.children[0]
    assert coalesce.type == ASTType.COALESCE_EXPRESSION
    assert coalesce.children[1].type == ASTType.COALESCE_EXPRESSION
    assert coalesce.children[1].children[1].type == ASTType.LOGICAL_EXPRESSION


def test_long_coalesce_chain_parses_right_associatively(parse):
    operands = [f"option{i}" for i in range(1_200)]
    ast = parse(f"let result = {' ?? '.join([*operands, '0'])}\n")
    expression = ast["body"][0].children[0]
    for name in operands:
        assert expression.type == ASTType.COALESCE_EXPRESSION
        assert expression.children[0].value == name
        expression = expression.children[1]
    assert expression.type == ASTType.INTEGER_LITERAL


def test_record_destructuring_parses(parse):
    parse("""
record Point:
    x: int32
    y: int32

fn main() -> None:
    let Point { x, y: height } = Point { x: 1, y: 2 }
""")


@pytest.mark.parametrize("keyword,is_const", [("let", False), ("const", True)])
def test_destructuring_preserves_declaration_mutability(parse, keyword, is_const):
    ast = parse(f"fn main() -> None:\n    {keyword} (a, b) = (1, 2)\n")
    declaration = find_first(ast, ASTType.DESTRUCTURING_DECLARATION)
    assert declaration is not None
    assert declaration.metadata.get("is_const", False) is is_const


@pytest.mark.parametrize("pattern", ["(first, ...rest, last)", "(...a, ...b)", "(...(x, y),)", "(...rest)", "(,)"])
def test_rejects_invalid_rest_patterns(parse, pattern):
    with pytest.raises(ExceptionGroup):
        parse(f"fn main() -> None:\n    let {pattern} = (1, 2, 3)\n")


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [("(x)", ASTType.IDENTIFIER_PATTERN), ("(x,)", ASTType.TUPLE_PATTERN), ("()", ASTType.TUPLE_PATTERN)],
)
def test_grouping_and_tuple_pattern_shapes(parse, pattern, expected):
    ast = parse(f"fn main() -> None:\n    let {pattern} = (1,)\n")
    declaration = find_first(ast, ASTType.DESTRUCTURING_DECLARATION)
    assert declaration is not None
    assert declaration.children[1].type == expected


def test_destructuring_assignment_is_a_statement(parse):
    ast = parse("fn main() -> None:\n    let a = 1\n    let b = 2\n    (a, b) := (b, a)\n")
    assignment = find_first(ast, ASTType.DESTRUCTURING_ASSIGNMENT)
    assert assignment is not None
    assert assignment.children[1].type == ASTType.TUPLE_PATTERN


@pytest.mark.parametrize("pattern", ["[first, ...tail, last]", "[...a, ...b]", "[...(a, b)]"])
def test_list_match_rejects_invalid_rest(parse, pattern):
    with pytest.raises(ExceptionGroup):
        parse(
            f"fn main() -> None:\n    let values = [1, 2]\n    match values:\n        {pattern} => print(1)\n        _ => print(0)\n"
        )


@pytest.mark.parametrize("pattern", ["Point { x, ...rest }", "Point { ...rest: Tail, x }", "Point { ..._, ..._ }"])
def test_record_rest_rejects_missing_type_or_nonfinal_rest(parse, pattern):
    with pytest.raises(ExceptionGroup):
        parse(f"fn main() -> None:\n    let {pattern} = source\n")


@pytest.mark.parametrize(
    "source",
    [
        "fn main() -> None:\n    let a = 1\n    let b = 2\n    let value = ((a, b) := (b, a))\n",
        "fn main() -> None:\n    let a = 1\n    let b = 2\n    (a, b) += (1, 2)\n",
    ],
)
def test_destructuring_assignment_rejects_expression_and_compound_forms(parse, source):
    with pytest.raises(ExceptionGroup):
        parse(source)


@pytest.mark.parametrize(("target", "column"), [("f(a) + 1", 10), ("(a, 1)", 5)])
def test_invalid_assignment_target_reports_its_position(parse, target, column):
    with pytest.raises(ExceptionGroup) as error:
        parse(f"fn main() -> None:\n    {target} := (1, 2)\n")
    (item,) = error.value.exceptions
    assert (item.message, item.line, item.column) == ("Invalid assignment target", 2, column)
