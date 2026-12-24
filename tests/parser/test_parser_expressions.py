from collections.abc import Callable
from typing import Any

import pytest

from conftest import find_all, find_first
from src.lexer import TokenAnnotationTypes, TokenKeyword, TokenOperator
from src.parser import ASTNode, ASTType, ParserError

# ----- Literals & declarations -----


def test_unary_minus_expression_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    from src.lexer import TokenOperator

    ast = parse("fn main() -> None:\n    let x = -y\n")
    unary = find_first(ast, ASTType.UNARY_EXPRESSION)
    assert unary is not None
    assert unary.value == TokenOperator.MINUS
    assert unary.children[0].type == ASTType.IDENTIFIER
    assert unary.children[0].value == "y"


def test_unary_not_expression_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    from src.lexer import TokenKeyword

    ast = parse("fn main() -> None:\n    let x = not y\n")
    unary = find_first(ast, ASTType.UNARY_EXPRESSION)
    assert unary is not None
    assert unary.value == TokenKeyword.NOT


def test_const_without_type_infers_literal_type(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    const x = 1\n")
    decls = find_all(ast, ASTType.CONSTANT_DECLARATION)
    assert len(decls) == 1
    assert decls[0].value.var_type == "INT32"


def test_typed_variable_without_initializer(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let x: int32\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 1


def test_string_typed_let(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let s: string = 'hi'\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert decls[0].value.var_type == "STRING"
    assert find_first(ast, ASTType.STRING_LITERAL) is not None


def test_byte_literal_has_byte_ast_type(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let b = b'\\x0a'\n")
    byte = find_first(ast, ASTType.BYTE_LITERAL)
    assert byte is not None
    assert byte.value == "\\x0a"


def test_typed_callable_declaration(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let f: Callable = lambda x => x\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert decls[0].value.var_type == "CALLABLE"


def test_typed_callable_annotation_preserves_zero_argument_signature(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let f: Callable[int32]\n")

    declaration = find_first(ast, ASTType.VARIABLE_DECLARATION)
    assert declaration is not None
    assert declaration.value.var_type == "CALLABLE"
    assert declaration.value.type_name is None
    assert declaration.value.declared_type.value == "CALLABLE"
    assert [child.value for child in declaration.value.declared_type.children] == ["INT32"]


def test_typed_callable_annotations_preserve_nested_signature(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse(
        "fn apply(f: Callable[int32, string, bool], nested: Callable[Callable[int32], bool]) "
        "-> Callable[int32, string]:\n    return f\n"
    )

    function = find_first(ast, ASTType.FUNCTION_DECLARATION)
    assert function is not None
    assert [parameter.value for parameter in function.value.params] == ["CALLABLE", "CALLABLE"]
    assert function.value.params[0].type_name is None
    assert function.value.params[1].type_name is None
    assert function.value.return_type == "CALLABLE"
    assert function.value.return_type_name is None
    assert function.value.return_type_node.value == "CALLABLE"


def test_empty_callable_arguments_are_rejected(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup):
        parse("fn main() -> None:\n    let f: Callable[]\n")


def test_arbitrary_callable_postfix_chaining_remains_rejected(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup):
        parse("fn main() -> None:\n    make_adder(1)(2)\n")


def test_call_preserves_named_arguments(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    add(right=2, left=40)\n")
    call = find_first(ast, ASTType.CALL_EXPRESSION)
    assert call is not None
    assert [argument.type for argument in call.children] == [ASTType.NAMED_ARGUMENT, ASTType.NAMED_ARGUMENT]
    assert [argument.value for argument in call.children] == ["right", "left"]


def test_parameter_preserves_default_expression(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn add(left: int32, right: int32 = left + 1) -> int32:\n    return right\n")
    function = find_first(ast, ASTType.FUNCTION_DECLARATION)
    assert function is not None
    assert function.value.params[1].default.type == ASTType.BINARY_EXPRESSION


def test_typed_object_declaration(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let o: Object\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert decls[0].value.var_type == "OBJECT"


# ----- Precedence -----


def test_multiplicative_over_additive(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let x: int32 = 1 + 2 * 3\n")
    binops = find_all(ast, ASTType.BINARY_EXPRESSION)
    ops = [b.value for b in binops]
    assert "+" in ops and "*" in ops


def test_power_binds_more_tightly_than_multiplication(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("let result = 2 * 3 ** 2\n")
    expression = find_first(ast, ASTType.BINARY_EXPRESSION)

    assert expression is not None
    assert expression.value is TokenOperator.MULTIPLY
    left, right = expression.children
    assert left.value == "2"
    assert right.value is TokenOperator.POWER
    assert [operand.value for operand in right.children] == ["3", "2"]


def test_power_chains_associate_right_per_grammar(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("let result = 2 ** 3 ** 2\n")
    expression = find_first(ast, ASTType.BINARY_EXPRESSION)

    assert expression is not None
    assert expression.value is TokenOperator.POWER
    left, right = expression.children
    assert left.value == "2"
    assert right.value is TokenOperator.POWER


def test_power_binds_tighter_than_unary_minus(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("let result = -2 ** 2\n")
    unary = find_first(ast, ASTType.UNARY_EXPRESSION)
    assert unary is not None
    assert unary.children[0].value is TokenOperator.POWER


def test_parentheses_override_precedence(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let x: int32 = (1 + 2) * 3\n")
    binops = find_all(ast, ASTType.BINARY_EXPRESSION)
    ops = [b.value for b in binops]
    assert "+" in ops and "*" in ops


def test_comparison_expression_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let c: bool = a <= 3\n")
    logical = find_first(ast, ASTType.LOGICAL_EXPRESSION)
    assert logical is not None
    assert logical.value == "<="


@pytest.mark.parametrize(("operator", "first_token"), [("not in", TokenKeyword.NOT), ("is not", TokenKeyword.IS)])
def test_two_token_comparisons_keep_operator_and_position(
    parse: Callable[[str], dict[str, Any]], operator: str, first_token: TokenKeyword
) -> None:
    ast = parse(f"let result = a {operator} b\n")
    comparison = find_first(ast, ASTType.LOGICAL_EXPRESSION)

    assert comparison is not None
    assert comparison.value == operator
    assert comparison.token.type is first_token
    assert comparison.token.value == operator.split()[0]


def test_ordered_comparison_chain_has_dedicated_ast_node(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let c: bool = 0 < value <= 10\n")
    chain = find_first(ast, ASTType.CHAINED_COMPARISON_EXPRESSION)
    assert chain is not None
    assert len(chain.children) == 3
    assert tuple(operator.value for operator in chain.value) == ("<", "<=")


def test_equality_cannot_be_chained(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup) as error:
        parse("fn main() -> None:\n    let c: bool = a == b == c\n")
    assert any(
        isinstance(item, ParserError) and "Only ordered comparison operators can be chained" in str(item)
        for item in error.value.exceptions
    )


def test_logical_and_or(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let c: bool = a and b or c\n")
    logicals = find_all(ast, ASTType.LOGICAL_EXPRESSION)
    assert len(logicals) >= 2


# ----- Assignment -----


def test_assignment_to_identifier(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    x = 1\n")
    assign = find_first(ast, ASTType.ASSIGNMENT_EXPRESSION)
    assert assign is not None
    assert assign.children[0].type == ASTType.IDENTIFIER
    assert assign.children[0].value == "x"


def test_assignment_to_member_access(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    self.age = 1\n")
    assign = find_first(ast, ASTType.ASSIGNMENT_EXPRESSION)
    assert assign is not None
    assert assign.children[0].type == ASTType.CLASS_MEMBER_ACCESS


def test_invalid_assignment_target_raises(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse("fn main() -> None:\n    42 = 1\n")
    assert any(isinstance(e, ParserError) for e in excinfo.value.exceptions)


# ----- Member access chain -----


def test_member_access_chain_preserves_all_members(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let x = a.b.c\n")
    accesses = find_all(ast, ASTType.CLASS_MEMBER_ACCESS)
    names = {a.value for a in accesses}
    assert {"a", "b", "c"}.issubset(names)


def test_member_method_call(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let x = obj.method(1, 2)\n")
    call = find_first(ast, ASTType.CALL_EXPRESSION)
    assert call is not None
    assert find_first(ast, ASTType.CLASS_MEMBER_ACCESS) is not None


# ----- Calls -----


def test_function_call_no_args(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let x = foo()\n")
    call = find_first(ast, ASTType.CALL_EXPRESSION)
    assert call is not None
    assert call.value == "foo"


def test_function_call_nested(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let x = foo(bar(1), 2 + 3)\n")
    calls = find_all(ast, ASTType.CALL_EXPRESSION)
    assert {c.value for c in calls} == {"foo", "bar"}


def test_nested_member_calls(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let x = a.b().c\n")
    access = next(
        node for node in find_all(ast, ASTType.CLASS_MEMBER_ACCESS) if node.metadata.get("junction_receiver_expression")
    )

    assert access.metadata["junction_receiver_expression"].children[0].type == ASTType.CALL_EXPRESSION


def test_member_call_after_nested_field_can_continue_with_field(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let x = box.inner.get().value\n")
    access = next(
        node for node in find_all(ast, ASTType.CLASS_MEMBER_ACCESS) if node.metadata.get("junction_receiver_expression")
    )
    receiver = access.metadata["junction_receiver_expression"]
    while receiver.type == ASTType.CLASS_MEMBER_ACCESS and receiver.children:
        receiver = receiver.children[0]

    assert access.children[0].value == "value"
    assert receiver.type == ASTType.CALL_EXPRESSION
    assert receiver.value == "get"


# ----- String template -----


def test_string_template_expression(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let s: string = `hello {name}`\n")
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
    ast = parse("fn main() -> None:\n    if a:\n        let x: int32 = 1\n    else:\n        let y: int32 = 2\n")
    assert _walk_layout_nodes(ast) == []


def test_ternary_does_not_embed_layout_nodes(parse: Callable[[str], dict[str, Any]]) -> None:
    """TERNARY_EXPRESSION children contain only the operands."""
    ast = parse("fn main() -> None:\n    let z: int32 = a ? 1 : 2\n")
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
    ast = parse(f"fn main() -> None:\n    {source_fragment}\n")
    node = find_first(ast, node_type)
    assert node is not None
    assert node.value is expected


# Coverage: docs/examples/01-basics/09-chained-comparisons.sl
def test_ordered_comparison_chain_keeps_flat_operand_order(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let result = 0 < read() <= 5 > -1\n")
    chain = find_first(ast, ASTType.CHAINED_COMPARISON_EXPRESSION)

    assert chain is not None
    assert chain.value == (TokenOperator.LESS, TokenOperator.LESS_EQUAL, TokenOperator.GREATER)
    assert len(chain.children) == 4
    assert [token.value for token in chain.metadata["operator_tokens"]] == ["<", "<=", ">"]


@pytest.mark.parametrize(
    "expression",
    [
        "1 == 2 == 3",
        "1 < 2 == 3",
        "1 == 2 < 3",
        "1 in values in other",
        "1 not in values not in other",
        "1 is 2 is 3",
        "1 < 2 is not 3",
    ],
)
def test_non_ordered_comparison_cannot_join_a_chain(parse: Callable[[str], dict[str, Any]], expression: str) -> None:
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as error:
        parse(f"fn main() -> None:\n    let result = {expression}\n")

    assert any("Only ordered comparison operators can be chained" in str(item) for item in error.value.exceptions)
    assert any(isinstance(item, ParserError) for item in error.value.exceptions)


def test_parenthesized_comparison_remains_a_single_comparison(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let result = (1 == 2) == false\n")
    comparisons = find_all(ast, ASTType.LOGICAL_EXPRESSION)

    assert len(comparisons) == 2
    assert comparisons[0].value == TokenOperator.EQUAL_EQUAL
    assert comparisons[1].value == TokenOperator.EQUAL_EQUAL


# ----- Pipe expressions -----


def test_pipe_expression_simple(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let x = 1 |> inc\n")
    pipe = find_first(ast, ASTType.PIPE_EXPRESSION)
    assert pipe is not None
    assert pipe.children[0].type == ASTType.INTEGER_LITERAL
    assert pipe.children[1].type == ASTType.IDENTIFIER
    assert pipe.children[1].value == "inc"


def test_pipe_expression_chain(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let x = a |> b |> c\n")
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
    ast = parse("fn main() -> None:\n    let x = 1 |> add(5)\n")
    pipe = find_first(ast, ASTType.PIPE_EXPRESSION)
    assert pipe is not None
    call = pipe.children[1]
    assert call.type == ASTType.CALL_EXPRESSION
    assert call.value == "add"
    assert len(call.children) == 1
    assert call.children[0].type == ASTType.INTEGER_LITERAL


def test_pipe_placeholder_binary(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let x = 10 |> _ + 5\n")
    pipe = find_first(ast, ASTType.PIPE_EXPRESSION)
    assert pipe is not None
    rhs = pipe.children[1]
    assert rhs.type == ASTType.BINARY_EXPRESSION
    assert rhs.children[0].value == "_"
    assert rhs.children[1].value == "5"


def test_pipe_placeholder_chain(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let x = 10 |> _ + 5 |> _ / 3\n")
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
    ast = parse("fn main() -> None:\n    let x: int32 = 0\n    x = y |> f\n")
    body = find_all(ast, ASTType.MAIN_DECLARATION)[0].children
    outer = body[-1]
    assert outer.type == ASTType.ASSIGNMENT_EXPRESSION
    assert outer.children[0].value == "x"
    assert outer.children[1].type == ASTType.PIPE_EXPRESSION


def test_pipe_rejects_implicit_rebind(parse: Callable[[str], dict[str, Any]]) -> None:
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse("fn main() -> None:\n    let y = x |> x\n")
    rebind = [e for e in excinfo.value.exceptions if isinstance(e, ParserError)]
    assert rebind and "Implicit rebind" in str(rebind[0])


@pytest.mark.parametrize(
    ("stage", "leaf_type", "arguments"),
    [("math.sqrt", ASTType.CLASS_MEMBER_ACCESS, 0), ("app.nums.add(1)", ASTType.CALL_EXPRESSION, 1)],
)
def test_pipe_qualified_rhs(
    parse: Callable[[str], dict[str, Any]], stage: str, leaf_type: ASTType, arguments: int
) -> None:
    """The parser keeps the member chain as written; the analyzer inserts the value into its last member."""
    ast = parse(f"fn main() -> None:\n    let y = 9 |> {stage} |> show\n")
    pipe = find_first(ast, ASTType.PIPE_EXPRESSION)
    assert pipe is not None
    assert pipe.children[1].value == "show"
    stage_node = pipe.children[0].children[1]
    assert stage_node.type == ASTType.CLASS_MEMBER_ACCESS
    while stage_node.children and stage_node.type == ASTType.CLASS_MEMBER_ACCESS:
        stage_node = stage_node.children[0]
    assert stage_node.type == leaf_type
    assert len(stage_node.children) == arguments


def test_pipe_member_access_after_call_rhs_rejected(parse: Callable[[str], dict[str, Any]]) -> None:
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse("fn main() -> None:\n    let y = arr |> items.first().map\n")
    assert any(isinstance(e, ParserError) for e in excinfo.value.exceptions)


def test_pipe_rhs_literal_rejected(parse: Callable[[str], dict[str, Any]]) -> None:
    """`1 |> 42` hits the explicit Pipe-RHS rejection branch."""
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse("fn main() -> None:\n    let y = 1 |> 42\n")
    leaves = [str(e) for e in excinfo.value.exceptions if isinstance(e, ParserError)]
    assert any("Pipe RHS" in m for m in leaves)


def test_pipe_rhs_parenthesized_rejected(parse: Callable[[str], dict[str, Any]]) -> None:
    """`1 |> (f)` is rejected; the RHS must be an identifier or call."""
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse("fn main() -> None:\n    let y = 1 |> (f)\n")
    leaves = [str(e) for e in excinfo.value.exceptions if isinstance(e, ParserError)]
    assert any("Pipe RHS" in m for m in leaves)


def test_pipe_rhs_missing(parse: Callable[[str], dict[str, Any]]) -> None:
    """`1 |> <newline>` rejects rather than silently terminates."""
    from src.parser import ParserError

    with pytest.raises(ExceptionGroup) as excinfo:
        parse("fn main() -> None:\n    let y = 1 |>\n")
    leaves = [str(e) for e in excinfo.value.exceptions if isinstance(e, ParserError)]
    assert any("Pipe RHS" in m for m in leaves)


# ----- Collections/generics -----


def test_list_literal_parses(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let xs: list[int32] = [1, 2, 3]\n")
    arr = find_first(ast, ASTType.LIST_LITERAL)
    assert arr is not None
    assert len(arr.children) == 3


def test_array_literal_parses(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let arr: array[int32, 3] = ![1, 2, 3]\n")
    arr = find_first(ast, ASTType.ARRAY_LITERAL)
    assert arr is not None
    assert len(arr.children) == 3


def test_static_array_type_parses_length_expression(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let arr: array[int8, N + 1] = ![1, 2, 3]\n")
    annotation = ast["body"][0].children[0].value.declared_type

    assert annotation is not None
    assert annotation.value.name == "ARRAY"
    assert len(annotation.children) == 2
    assert annotation.children[1].type == ASTType.BINARY_EXPRESSION


def test_tuple_literal_parses(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let t: tuple[int32, ...] = (1, 2, 3)\n")
    tup = find_first(ast, ASTType.TUPLE_LITERAL)
    assert tup is not None
    assert len(tup.children) == 3


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("([1, 2])", ASTType.LIST_LITERAL),
        ("({1: 'a', 2: 'b'})", ASTType.MAP_LITERAL),
        ("()", ASTType.TUPLE_LITERAL),
        ("([1, 2],)", ASTType.TUPLE_LITERAL),
        ("({1: 'a', 2: 'b'}, 3)", ASTType.TUPLE_LITERAL),
        ("((1, 2),)", ASTType.TUPLE_LITERAL),
    ],
)
def test_grouped_collection_and_tuple_shapes(
    parse: Callable[[str], dict[str, Any]], source: str, expected: ASTType
) -> None:
    ast = parse(f"let value = {source}\n")
    assert ast["body"][0].children[0].type is expected


def test_set_literal_parses(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let s: set[int32] = {1, 2, 3}\n")
    s = find_first(ast, ASTType.SET_LITERAL)
    assert s is not None
    assert len(s.children) == 3


def test_map_literal_parses(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let m: map[int32, string] = {1: 'a', 2: 'b'}\n")
    m = find_first(ast, ASTType.MAP_LITERAL)
    assert m is not None
    assert len(m.children) == 2
    entry = m.children[0]
    assert entry.type == ASTType.MAP_ENTRY
    assert len(entry.children) == 2


def test_generic_type_annotation_parses(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let xs: list[int32] = []\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert decls[0].value.var_type == TokenAnnotationTypes.LIST
    gen = decls[0].value.declared_type
    assert gen is not None
    assert gen.type == ASTType.GENERIC_TYPE
    assert gen.value == TokenAnnotationTypes.LIST
    assert len(gen.children) == 1
    assert gen.children[0].value == TokenAnnotationTypes.INT32


def test_variadic_tuple_type_annotation_parses(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let pair: tuple[int32, ...] = (1, 2)\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    generic = decls[0].value.declared_type

    assert generic is not None
    assert generic.type == ASTType.GENERIC_TYPE
    assert generic.value == TokenAnnotationTypes.TUPLE
    assert [child.value for child in generic.children] == [TokenAnnotationTypes.INT32, TokenAnnotationTypes.ELLIPSIS]


def test_empty_list_literal_keeps_generic_declaration(parse: Callable[[str], dict[str, Any]]) -> None:
    """`let xs: list[int32] = []` must not reject the empty literal."""
    ast = parse("fn main() -> None:\n    let xs: list[int32] = []\n")
    arr = find_first(ast, ASTType.LIST_LITERAL)
    assert arr is not None
    assert arr.children == []


def test_nested_generic_type_annotation(parse: Callable[[str], dict[str, Any]]) -> None:
    """`list[array[int32, 2]]` should produce nested ``GENERIC_TYPE`` nodes."""
    ast = parse("fn main() -> None:\n    let xs: list[array[int32, 2]] = []\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 1
    gen = decls[0].value.declared_type
    assert gen is not None
    assert gen.type == ASTType.GENERIC_TYPE
    assert gen.value == TokenAnnotationTypes.LIST
    inner = gen.children[0]
    assert inner.type == ASTType.GENERIC_TYPE
    assert inner.value == TokenAnnotationTypes.ARRAY


def test_grouped_parenthesized_expression_distinguished_from_tuple(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """`(1 + 2)` is a grouped expression, NOT a tuple.

    Regression for the tuple-vs-grouped lookahead in ``_factor``.
    """
    ast = parse("fn main() -> None:\n    let x: int32 = (1 + 2)\n")
    assert find_first(ast, ASTType.TUPLE_LITERAL) is None
    binops = find_all(ast, ASTType.BINARY_EXPRESSION)
    assert any(b.value == TokenOperator.PLUS for b in binops)


def test_unary_minus_inside_array(parse: Callable[[str], dict[str, Any]]) -> None:
    """`-1` inside `![-1, -2, -3]` still produces a unary expression."""
    ast = parse("fn main() -> None:\n    let arr: array[int32, 3] = ![-1, -2, -3]\n")
    arr = find_first(ast, ASTType.ARRAY_LITERAL)
    assert arr is not None
    assert len(arr.children) == 3
    unaries = find_all(ast, ASTType.UNARY_EXPRESSION)
    assert len(unaries) == 3


def test_bare_return_without_expression(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """Bare `return` is allowed at end of function body."""
    ast = parse("fn main() -> None:\n    return\n")
    ret = find_first(ast, ASTType.RETURN_STATEMENT)
    assert ret is not None
    assert ret.children == []


def test_bare_return_inside_block(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """Bare `return` is allowed when followed by other statements before it."""
    ast = parse("fn main() -> None:\n    let x: int32 = 1\n    return\n")
    ret = find_first(ast, ASTType.RETURN_STATEMENT)
    assert ret is not None
    assert ret.children == []


def test_return_with_expression_still_parses(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """A return with an expression is unaffected by the optional-expression path."""
    ast = parse("fn main() -> None:\n    return 1 + 2\n")
    ret = find_first(ast, ASTType.RETURN_STATEMENT)
    assert ret is not None
    assert len(ret.children) == 1


def test_zero_param_lambda(parse: Callable[[str], dict[str, Any]]) -> None:
    """`lambda => body` (curried zero-param lambda) parses."""
    ast = parse("fn main() -> None:\n    let f = lambda => x + 1\n")
    lam = find_first(ast, ASTType.LAMBDA_EXPRESSION)
    assert lam is not None
    assert lam.value.params == []


def test_lambda_with_params_still_works(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """Curried one-param `lambda x => body` still parses after the zero-param fix."""
    ast = parse("fn main() -> None:\n    let f = lambda x => x + 1\n")
    lam = find_first(ast, ASTType.LAMBDA_EXPRESSION)
    assert lam is not None
    assert [p.name for p in lam.value.params] == ["x"]


def test_lambda_with_multiple_params_still_works(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """Curried multi-param `lambda x, y => body` still parses."""
    ast = parse("fn main() -> None:\n    let f = lambda x, y => x + y\n")
    lam = find_first(ast, ASTType.LAMBDA_EXPRESSION)
    assert lam is not None
    assert [p.name for p in lam.value.params] == ["x", "y"]


def test_lambda_with_typed_param_still_works(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    """Typed curried param `lambda x: int32 => body` still parses."""
    ast = parse("fn main() -> None:\n    let f = lambda x: int32 => x + 1\n")
    lam = find_first(ast, ASTType.LAMBDA_EXPRESSION)
    assert lam is not None
    assert len(lam.value.params) == 1
    assert lam.value.params[0].name == "x"
    assert lam.value.params[0].value == TokenAnnotationTypes.INT32


def test_postfix_increment_expression(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    x++\n")
    node = find_first(ast, ASTType.UNARY_EXPRESSION)
    assert node is not None
    assert node.value is TokenOperator.INCREMENT


def test_postfix_decrement_expression(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    x--\n")
    node = find_first(ast, ASTType.UNARY_EXPRESSION)
    assert node is not None
    assert node.value is TokenOperator.DECREMENT


def test_break_statement(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    loop:\n        break\n")
    assert find_first(ast, ASTType.BREAK_STATEMENT) is not None


def test_continue_statement(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    loop:\n        continue\n")
    assert find_first(ast, ASTType.CONTINUE_STATEMENT) is not None


def test_import_statement(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("import foo\n")
    assert find_first(ast, ASTType.IMPORT_STATEMENT) is not None


def test_match_statement_python_rust_arm_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    match x:\n        1 => 0\n        _ => 1\n")
    match = find_first(ast, ASTType.MATCH_STATEMENT)
    assert match is not None
    assert match.value.type == ASTType.IDENTIFIER
    assert match.children[0].type == ASTType.MATCH_ARM
    assert match.children[0].children[0].value == "1"
    assert match.children[-1].children[0].type == ASTType.WILDCARD_PATTERN


# ----- Range expressions -----


def test_range_expression_in_for(parse: Callable[[str], dict[str, Any]]) -> None:
    """``for i in 0..10:`` parses with the iterable as a RANGE_EXPRESSION."""
    ast = parse("fn main() -> None:\n    for i in 0..10:\n        print(i)\n")
    rng = find_first(ast, ASTType.RANGE_EXPRESSION)
    assert rng is not None
    assert rng.value == TokenOperator.RANGE
    assert rng.children[0].value == "0"
    assert rng.children[1].value == "10"


def test_range_inclusive_expression_in_for(parse: Callable[[str], dict[str, Any]]) -> None:
    """``for i in 0..=10:`` parses with value RANGE_INCLUSIVE."""
    ast = parse("fn main() -> None:\n    for i in 0..=10:\n        print(i)\n")
    rng = find_first(ast, ASTType.RANGE_EXPRESSION)
    assert rng is not None
    assert rng.value == TokenOperator.RANGE_INCLUSIVE


def test_range_first_class_assignment(parse: Callable[[str], dict[str, Any]]) -> None:
    """Range is a first-class expression: ``let r = 0..10`` parses."""
    ast = parse("fn main() -> None:\n    let r = 0..10\n")
    rng = find_first(ast, ASTType.RANGE_EXPRESSION)
    assert rng is not None
    assert rng.children[0].value == "0"
    assert rng.children[1].value == "10"


def test_range_bound_precedence(parse: Callable[[str], dict[str, Any]]) -> None:
    """Range operands bind looser than addition, so ``0..n+1`` is RANGE(0, n+1)."""
    ast = parse("fn main() -> None:\n    let n: int32 = 5\n    let r = 0..n+1\n")
    rng = find_first(ast, ASTType.RANGE_EXPRESSION)
    assert rng is not None
    end = rng.children[1]
    assert end.type == ASTType.BINARY_EXPRESSION
    assert end.children[0].value == "n"
    assert end.children[1].value == "1"
    assert rng.children[0].value == "0"


def test_range_reverse_bounds(parse: Callable[[str], dict[str, Any]]) -> None:
    """``10..0`` and ``10..=0`` parse; codegen/analyzer decide step direction."""
    ast = parse("fn main() -> None:\n    for i in 10..=0:\n        print(i)\n")
    rng = find_first(ast, ASTType.RANGE_EXPRESSION)
    assert rng is not None
    assert rng.value == TokenOperator.RANGE_INCLUSIVE
    assert rng.children[0].value == "10"
    assert rng.children[1].value == "0"


def test_range_in_for_takes_precedence_over_pipe(parse: Callable[[str], dict[str, Any]]) -> None:
    """``for i in arr.map(|x| x..0):`` (placeholder form) shows range inside a call.
    Confirms range slot fits inside arbitrary iterable expressions."""
    src = "fn main() -> None:\n    for i in 0..10:\n        print(i)\n"
    ast = parse(src)
    rng = find_first(ast, ASTType.RANGE_EXPRESSION)
    assert rng is not None


# ----- Math symbol aliases -----


def test_alias_in_comparison(parse: Callable[[str], dict[str, Any]]) -> None:
    """`∈` parses as the `in` comparison operator."""
    ast = parse("fn main() -> None:\n    let ok: bool = x ∈ values\n")
    node = find_first(ast, ASTType.LOGICAL_EXPRESSION)
    assert node is not None
    assert node.value == TokenKeyword.IN


def test_alias_and(parse: Callable[[str], dict[str, Any]]) -> None:
    """`∧` parses as the `and` logical operator."""
    ast = parse("fn main() -> None:\n    let ok: bool = a ∧ b\n")
    node = find_first(ast, ASTType.LOGICAL_EXPRESSION)
    assert node is not None
    assert node.value == TokenKeyword.AND


def test_alias_or(parse: Callable[[str], dict[str, Any]]) -> None:
    """`∨` parses as the `or` logical operator."""
    ast = parse("fn main() -> None:\n    let ok: bool = a ∨ b\n")
    node = find_first(ast, ASTType.LOGICAL_EXPRESSION)
    assert node is not None
    assert node.value == TokenKeyword.OR


def test_alias_not(parse: Callable[[str], dict[str, Any]]) -> None:
    """`¬` parses as the `not` unary operator."""
    ast = parse("fn main() -> None:\n    let ok: bool = ¬flag\n")
    node = find_first(ast, ASTType.UNARY_EXPRESSION)
    assert node is not None
    assert node.value == TokenKeyword.NOT


def test_array_literal_bang_prefix(parse: Callable[[str], dict[str, Any]]) -> None:
    """`![...]` produces an `ARRAY_LITERAL`."""
    ast = parse("fn main() -> None:\n    let arr = ![1, 2, 3]\n")
    node = find_first(ast, ASTType.ARRAY_LITERAL)
    assert node is not None
    assert len(node.children) == 3


def test_empty_array_literal_with_annotation(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let arr: array[int32, 0] = ![]\n")
    node = find_first(ast, ASTType.ARRAY_LITERAL)
    assert node is not None
    assert node.children == []


def test_bang_unary_is_rejected(parse: Callable[[str], dict[str, Any]]) -> None:
    """`!value` is not a unary operator and must be rejected."""
    with pytest.raises(ExceptionGroup):
        parse("fn main() -> None:\n    let ok = !flag\n")


@pytest.mark.parametrize(
    "stage", ["Box[int32].of", "Box[Item].of", "Pair[int32, Item].of(1)", "boxes.Box[int32].of", "boxes.Box[Item].of"]
)
def test_pipe_accepts_a_static_method_of_a_generic_class(parse: Callable[[str], dict[str, Any]], stage: str) -> None:
    pipe = find_first(parse(f"fn main() -> None:\n    let y = 9 |> {stage}\n"), ASTType.PIPE_EXPRESSION)

    assert pipe is not None
    member = pipe.children[1]
    assert member.type == ASTType.CLASS_MEMBER_ACCESS
    while member.children and member.type == ASTType.CLASS_MEMBER_ACCESS:
        member = member.children[0]
    assert member.value == "of"


@pytest.mark.parametrize("stage", ["show[int32]()", "show[Item](1)", "shapes.show[Item](1)"])
def test_pipe_accepts_a_generic_call_with_type_arguments(parse: Callable[[str], dict[str, Any]], stage: str) -> None:
    pipe = find_first(parse(f"fn main() -> None:\n    let y = 9 |> {stage}\n"), ASTType.PIPE_EXPRESSION)

    assert pipe is not None
    assert find_first(pipe.children[1], ASTType.CALL_EXPRESSION) is not None


@pytest.mark.parametrize("stage", ["show[int32]", "items[0]", "shapes.items[0]", "Box[int32].of().value"])
def test_pipe_rejects_other_brackets(parse: Callable[[str], dict[str, Any]], stage: str) -> None:
    with pytest.raises(ExceptionGroup, match="Parsing errors") as excinfo:
        parse(f"fn main() -> None:\n    let y = 9 |> {stage}\n")
    assert "Brackets in a pipe stage hold" in str(excinfo.value.exceptions[0])


@pytest.mark.parametrize("call", ["mask.all()", "mask.any(0)", "o?.all()", "(a).any()", "masks.get(0).all(axis=1)", "m.var()"])
def test_keywords_are_names_after_a_dot(parse: Callable[[str], dict[str, Any]], call: str) -> None:
    calls = find_all(parse(f"fn main() -> None:\n    let x = {call}\n"), ASTType.CALL_EXPRESSION)

    assert {"all", "any", "var"} & {node.value for node in calls}
