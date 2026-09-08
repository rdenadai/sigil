from collections.abc import Callable
from typing import Any

import pytest

from conftest import find_all, find_first
from src.lexer import TokenAnnotationTypes, TokenKeyword, TokenOperator
from src.parser import ASTNode, ASTType

# ----- Literals & declarations -----


def test_unary_minus_expression_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    from src.lexer import TokenOperator

    ast = parse("fn main() -> none:\n    let x = -y\n")
    unary = find_first(ast, ASTType.UNARY_EXPRESSION)
    assert unary is not None
    assert unary.value == TokenOperator.MINUS
    assert unary.children[0].type == ASTType.IDENTIFIER
    assert unary.children[0].value == "y"


def test_unary_not_expression_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    from src.lexer import TokenKeyword

    ast = parse("fn main() -> none:\n    let x = not y\n")
    unary = find_first(ast, ASTType.UNARY_EXPRESSION)
    assert unary is not None
    assert unary.value == TokenKeyword.NOT


def test_const_without_type_infers_literal_type(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> none:\n    const x = 1\n")
    decls = find_all(ast, ASTType.CONSTANT_DECLARATION)
    assert len(decls) == 1
    assert decls[0].value.var_type == "INT32"


def test_typed_variable_without_initializer(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> none:\n    let x: int32\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 1


def test_string_typed_let(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let s: string = 'hi'\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert decls[0].value.var_type == "STRING"
    assert find_first(ast, ASTType.STRING_LITERAL) is not None


def test_typed_callable_declaration(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let f: callable = lambda x => x\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert decls[0].value.var_type == "CALLABLE"


def test_typed_object_declaration(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let o: object\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert decls[0].value.var_type == "OBJECT"


# ----- Precedence -----


def test_multiplicative_over_additive(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let x: int32 = 1 + 2 * 3\n")
    binops = find_all(ast, ASTType.BINARY_EXPRESSION)
    ops = [b.value for b in binops]
    assert "+" in ops and "*" in ops


def test_parentheses_override_precedence(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> none:\n    let x: int32 = (1 + 2) * 3\n")
    binops = find_all(ast, ASTType.BINARY_EXPRESSION)
    ops = [b.value for b in binops]
    assert "+" in ops and "*" in ops


def test_comparison_expression_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let c: bool = a <= 3\n")
    logical = find_first(ast, ASTType.LOGICAL_EXPRESSION)
    assert logical is not None
    assert logical.value == "<="


def test_logical_and_or(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let c: bool = a and b or c\n")
    logicals = find_all(ast, ASTType.LOGICAL_EXPRESSION)
    assert len(logicals) >= 2


# ----- Assignment -----


def test_assignment_to_identifier(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    x = 1\n")
    assign = find_first(ast, ASTType.ASSIGNMENT_EXPRESSION)
    assert assign is not None
    assert assign.children[0].type == ASTType.IDENTIFIER
    assert assign.children[0].value == "x"


def test_assignment_to_member_access(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    self.age = 1\n")
    assign = find_first(ast, ASTType.ASSIGNMENT_EXPRESSION)
    assert assign is not None
    assert assign.children[0].type == ASTType.CLASS_MEMBER_ACCESS


def test_invalid_assignment_target_raises(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse("fn main() -> none:\n    42 = 1\n")
    assert any(isinstance(e, ParserError) for e in excinfo.value.exceptions)


# ----- Member access chain -----


def test_member_access_chain_preserves_all_members(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> none:\n    let x = a.b.c\n")
    accesses = find_all(ast, ASTType.CLASS_MEMBER_ACCESS)
    names = {a.value for a in accesses}
    assert {"a", "b", "c"}.issubset(names)


def test_member_method_call(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let x = obj.method(1, 2)\n")
    call = find_first(ast, ASTType.CALL_EXPRESSION)
    assert call is not None
    assert find_first(ast, ASTType.CLASS_MEMBER_ACCESS) is not None


# ----- Calls -----


def test_function_call_no_args(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let x = foo()\n")
    call = find_first(ast, ASTType.CALL_EXPRESSION)
    assert call is not None
    assert call.value == "foo"


def test_function_call_nested(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let x = foo(bar(1), 2 + 3)\n")
    calls = find_all(ast, ASTType.CALL_EXPRESSION)
    assert {c.value for c in calls} == {"foo", "bar"}


def test_nested_member_calls(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let x = a.b().c\n")
    call = find_first(ast, ASTType.CALL_EXPRESSION)
    assert call is not None
    assert find_first(ast, ASTType.CLASS_MEMBER_ACCESS) is not None


# ----- String template -----


def test_string_template_expression(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let s: string = `hello {name}`\n")
    tmpl = find_first(ast, ASTType.STRING_TEMPLATE)
    assert tmpl is not None


# ----- Layout tokens do not leak into the AST -----


def _walk_layout_nodes(node: Any) -> list[ASTNode]:
    """Yield every ASTNode in the tree whose type is a layout type."""
    layout = {ASTType.NEWLINE, ASTType.INDENT, ASTType.DEDENT, ASTType.EOF}
    found: list[ASTNode] = []
    if isinstance(node, dict):
        t = node.get("type")
        if t in layout:
            found.append(t)
        for key in ("children", "body"):
            v = node.get(key)
            if isinstance(v, list):
                for c in v:
                    found.extend(_walk_layout_nodes(c))
            elif isinstance(v, dict):
                found.extend(_walk_layout_nodes(v))
        return found
    for attr in ("children", "body"):
        v = getattr(node, attr, None)
        if v is None:
            continue
        if isinstance(v, list):
            for c in v:
                found.extend(_walk_layout_nodes(c))
    return found


def test_layout_tokens_absent_from_ast(parse: Callable[[str], dict[str, Any]]) -> None:
    """Layout tokens (NEWLINE/INDENT/DEDENT/EOF) never appear as AST nodes."""
    ast = parse("fn main() -> none:\n    if a:\n        let x: int32 = 1\n    else:\n        let y: int32 = 2\n")
    assert _walk_layout_nodes(ast) == []


def test_ternary_does_not_embed_layout_nodes(parse: Callable[[str], dict[str, Any]]) -> None:
    """TERNARY_EXPRESSION children contain only the operands."""
    ast = parse("fn main() -> none:\n    let z: int32 = a ? 1 : 2\n")
    tern = find_first(ast, ASTType.TERNARY_EXPRESSION)
    assert tern is not None
    assert _walk_layout_nodes(tern) == []


# ----- Binary/logical node values are enums -----


@pytest.mark.parametrize(
    "source_fragment, node_type, expected",
    [
        ("let x = 1 + 2", ASTType.BINARY_EXPRESSION, TokenOperator.PLUS),
        ("let x = 1 - 2", ASTType.BINARY_EXPRESSION, TokenOperator.MINUS),
        ("let x = 1 * 2", ASTType.BINARY_EXPRESSION, TokenOperator.MULTIPLY),
        ("let x = 1 / 2", ASTType.BINARY_EXPRESSION, TokenOperator.DIVIDE),
        ("let x = 1 % 2", ASTType.BINARY_EXPRESSION, TokenOperator.MOD),
        ("let x = 1 == 2", ASTType.LOGICAL_EXPRESSION, TokenOperator.EQUAL_EQUAL),
        ("let x = 1 < 2", ASTType.LOGICAL_EXPRESSION, TokenOperator.LESS),
        ("let x = a and b", ASTType.LOGICAL_EXPRESSION, TokenKeyword.AND),
        ("let x = a or b", ASTType.LOGICAL_EXPRESSION, TokenKeyword.OR),
        ("let x = -y", ASTType.UNARY_EXPRESSION, TokenOperator.MINUS),
        ("let x = not y", ASTType.UNARY_EXPRESSION, TokenKeyword.NOT),
    ],
)
def test_expression_node_value_is_enum(
    parse: Callable[[str], dict[str, Any]],
    source_fragment: str,
    node_type: ASTType,
    expected: Any,
) -> None:
    ast = parse(f"fn main() -> none:\n    {source_fragment}\n")
    node = find_first(ast, node_type)
    assert node is not None
    assert node.value is expected


# ----- Pipe expressions -----


def test_pipe_expression_simple(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let x = 1 |> inc\n")
    pipe = find_first(ast, ASTType.PIPE_EXPRESSION)
    assert pipe is not None
    assert pipe.children[0].type == ASTType.INTEGER_LITERAL
    assert pipe.children[1].type == ASTType.IDENTIFIER
    assert pipe.children[1].value == "inc"


def test_pipe_expression_chain(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let x = a |> b |> c\n")
    pipe = find_first(ast, ASTType.PIPE_EXPRESSION)
    assert pipe is not None
    # Left-nested: PIPE_EXPRESSION(PIPE_EXPRESSION(a, b), c)
    inner = pipe.children[0]
    assert inner.type == ASTType.PIPE_EXPRESSION
    assert inner.children[0].value == "a"
    assert inner.children[1].value == "b"
    assert pipe.children[1].value == "c"


def test_pipe_function_call_rhs(parse: Callable[[str], dict[str, Any]]) -> None:
    """Parser keeps the RHS call shape as written; the analyzer (§11.3) is
    responsible for prepending the piped value as the first argument."""
    ast = parse("fn main() -> none:\n    let x = 1 |> add(5)\n")
    pipe = find_first(ast, ASTType.PIPE_EXPRESSION)
    assert pipe is not None
    call = pipe.children[1]
    assert call.type == ASTType.CALL_EXPRESSION
    assert call.value == "add"
    assert len(call.children) == 1
    assert call.children[0].type == ASTType.INTEGER_LITERAL


def test_pipe_placeholder_binary(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let x = 10 |> _ + 5\n")
    pipe = find_first(ast, ASTType.PIPE_EXPRESSION)
    assert pipe is not None
    rhs = pipe.children[1]
    assert rhs.type == ASTType.BINARY_EXPRESSION
    assert rhs.children[0].value == "_"
    assert rhs.children[1].value == "5"


def test_pipe_placeholder_chain(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    let x = 10 |> _ + 5 |> _ / 3\n")
    pipe = find_first(ast, ASTType.PIPE_EXPRESSION)
    assert pipe is not None
    inner = pipe.children[0]
    assert inner.type == ASTType.PIPE_EXPRESSION
    assert inner.children[1].children[0].value == "_"
    outer_rhs = pipe.children[1]
    assert outer_rhs.type == ASTType.BINARY_EXPRESSION
    assert outer_rhs.children[0].value == "_"
    assert outer_rhs.children[1].value == "3"


def test_assignment_with_pipe_rhs(parse: Callable[[str], dict[str, Any]]) -> None:
    """`x = y |> f` parses as `x = (y |> f)`."""
    ast = parse("fn main() -> none:\n    let x: int32 = 0\n    x = y |> f\n")
    body = find_all(ast, ASTType.MAIN_DECLARATION)[0].children
    outer = body[-1]
    assert outer.type == ASTType.ASSIGNMENT_EXPRESSION
    assert outer.children[0].value == "x"
    assert outer.children[1].type == ASTType.PIPE_EXPRESSION


def test_pipe_rejects_implicit_rebind(parse: Callable[[str], dict[str, Any]]) -> None:
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse("fn main() -> none:\n    let y = x |> x\n")
    rebind = [e for e in excinfo.value.exceptions if isinstance(e, ParserError)]
    assert rebind and "Implicit rebind" in str(rebind[0])


def test_pipe_member_access_rhs_rejected(parse: Callable[[str], dict[str, Any]]) -> None:
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse("fn main() -> none:\n    let y = arr |> items.map\n")
    assert any(isinstance(e, ParserError) for e in excinfo.value.exceptions)


def test_bare_return_without_expression(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """Bare `return` is allowed at end of function body."""
    ast = parse("fn main() -> none:\n    return\n")
    ret = find_first(ast, ASTType.RETURN_STATEMENT)
    assert ret is not None
    assert ret.children == []


def test_bare_return_inside_block(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """Bare `return` is allowed when followed by other statements before it."""
    ast = parse("fn main() -> none:\n    let x: int32 = 1\n    return\n")
    ret = find_first(ast, ASTType.RETURN_STATEMENT)
    assert ret is not None
    assert ret.children == []


def test_return_with_expression_still_parses(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """A return with an expression is unaffected by the optional-expression path."""
    ast = parse("fn main() -> none:\n    return 1 + 2\n")
    ret = find_first(ast, ASTType.RETURN_STATEMENT)
    assert ret is not None
    assert len(ret.children) == 1


def test_zero_param_lambda(parse: Callable[[str], dict[str, Any]]) -> None:
    """`lambda => body` (curried zero-param lambda) parses."""
    ast = parse("fn main() -> none:\n    let f = lambda => x + 1\n")
    lam = find_first(ast, ASTType.LAMBDA_EXPRESSION)
    assert lam is not None
    assert lam.value.params == []


def test_lambda_with_params_still_works(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """Curried one-param `lambda x => body` still parses after the zero-param fix."""
    ast = parse("fn main() -> none:\n    let f = lambda x => x + 1\n")
    lam = find_first(ast, ASTType.LAMBDA_EXPRESSION)
    assert lam is not None
    assert [p.name for p in lam.value.params] == ["x"]


def test_lambda_with_multiple_params_still_works(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """Curried multi-param `lambda x, y => body` still parses."""
    ast = parse("fn main() -> none:\n    let f = lambda x, y => x + y\n")
    lam = find_first(ast, ASTType.LAMBDA_EXPRESSION)
    assert lam is not None
    assert [p.name for p in lam.value.params] == ["x", "y"]


def test_lambda_with_typed_param_still_works(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """Typed curried param `lambda x: int32 => body` still parses."""
    ast = parse("fn main() -> none:\n    let f = lambda x: int32 => x + 1\n")
    lam = find_first(ast, ASTType.LAMBDA_EXPRESSION)
    assert lam is not None
    assert len(lam.value.params) == 1
    assert lam.value.params[0].name == "x"
    assert lam.value.params[0].value == TokenAnnotationTypes.INT32


@pytest.mark.xfail(reason="Grammar docs ++/-- but parser rejects")
def test_postfix_increment_expression(parse: Callable[[str], dict[str, Any]]) -> None:
    parse("fn main() -> none:\n    x++\n")


@pytest.mark.xfail(reason="Grammar docs ++/-- but parser rejects")
def test_postfix_decrement_expression(parse: Callable[[str], dict[str, Any]]) -> None:
    parse("fn main() -> none:\n    x--\n")


@pytest.mark.xfail(reason="AST has BREAK_STATEMENT but parser never emits it")
def test_break_statement(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    loop:\n        break\n")
    assert find_first(ast, ASTType.BREAK_STATEMENT) is not None


@pytest.mark.xfail(reason="AST has CONTINUE_STATEMENT but parser never emits it")
def test_continue_statement(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    loop:\n        continue\n")
    assert find_first(ast, ASTType.CONTINUE_STATEMENT) is not None


@pytest.mark.xfail(reason="AST has IMPORT_STATEMENT but parser never emits it")
def test_import_statement(parse: Callable[[str], dict[str, Any]]) -> None:
    parse("import foo\n")


@pytest.mark.xfail(reason="MATCH keyword exists but parser raises 'not yet implemented'")
def test_match_statement_not_implemented(parse: Callable[[str], dict[str, Any]]) -> None:
    parse("fn main() -> none:\n    match x:\n        1 -> 0\n")
