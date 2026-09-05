"""Parametrized behavioral tests for the parser.

Each test asserts a structural invariant over a battery of inputs so we get
broad coverage with minimal duplication. If you find yourself writing the
same shape of test for many inputs, add it here.
"""

from typing import Any, Callable

import pytest

from src.parser import ASTType
from src.lexer import TokenAnnotationTypes

from conftest import find_all, find_first


# ----- Unary operators -----


@pytest.mark.parametrize(
    "operator, source_fragment",
    [
        ("-", "let x = -y"),
        ("not", "let x = not y"),
    ],
)
def test_unary_expression_parses(
    parse: Callable[[str], dict[str, Any]],
    operator: str,
    source_fragment: str,
) -> None:
    src = f"fn main() -> none:\n    {source_fragment}\n"
    ast = parse(src)
    unary = find_first(ast, ASTType.UNARY_EXPRESSION)
    assert unary is not None
    assert unary.children[0].type == ASTType.IDENTIFIER
    assert str(unary.value).lower() == operator


# ----- Binary arithmetic operators -----


@pytest.mark.parametrize(
    "op",
    ["+", "-", "*", "/", "%", "**", "//"],
)
def test_arithmetic_operator_parses(
    parse: Callable[[str], dict[str, Any]],
    op: str,
) -> None:
    ast = parse(f"fn main() -> none:\n    let x: int32 = 1 {op} 2\n")
    binops = find_all(ast, ASTType.BINARY_EXPRESSION)
    assert any(b.value == op for b in binops)


# ----- Comparison operators -----


@pytest.mark.parametrize(
    "op",
    ["<", "<=", ">", ">=", "==", "!="],
)
def test_comparison_operator_parses(
    parse: Callable[[str], dict[str, Any]],
    op: str,
) -> None:
    ast = parse(f"fn main() -> none:\n    let c: bool = a {op} b\n")
    comp = find_first(ast, ASTType.LOGICAL_EXPRESSION)
    assert comp is not None
    assert str(comp.value).endswith(op) or comp.value.value == op


# ----- Logical operators -----


@pytest.mark.parametrize(
    "op, expected_ast",
    [
        ("and", ASTType.LOGICAL_EXPRESSION),
        ("or", ASTType.LOGICAL_EXPRESSION),
    ],
)
def test_logical_operator_parses(
    parse: Callable[[str], dict[str, Any]],
    op: str,
    expected_ast: ASTType,
) -> None:
    ast = parse(f"fn main() -> none:\n    let c: bool = a {op} b\n")
    node = find_first(ast, expected_ast)
    assert node is not None


# ----- Variable declaration forms -----


@pytest.mark.parametrize(
    "kind",
    ["let", "const"],
)
def test_declaration_with_type_and_value(
    parse: Callable[[str], dict[str, Any]],
    kind: str,
) -> None:
    ast = parse(f"fn main() -> none:\n    {kind} x: int32 = 1\n")
    expected = ASTType.CONSTANT_DECLARATION if kind == "const" else ASTType.VARIABLE_DECLARATION
    assert find_first(ast, expected) is not None


@pytest.mark.parametrize(
    "kind",
    ["let", "const"],
)
def test_declaration_without_type_infers(
    parse: Callable[[str], dict[str, Any]],
    kind: str,
) -> None:
    ast = parse(f"fn main() -> none:\n    {kind} x = 1\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION) + find_all(ast, ASTType.CONSTANT_DECLARATION)
    assert len(decls) == 1
    assert decls[0].value.var_type == "INT32"


@pytest.mark.parametrize(
    "kind",
    ["let", "const"],
)
def test_typed_declaration_without_value(
    parse: Callable[[str], dict[str, Any]],
    kind: str,
) -> None:
    ast = parse(f"fn main() -> none:\n    {kind} x: int32\n")
    expected = ASTType.CONSTANT_DECLARATION if kind == "const" else ASTType.VARIABLE_DECLARATION
    assert find_first(ast, expected) is not None


# ----- Numeric literal types -----


@pytest.mark.parametrize(
    "literal, value_type",
    [
        ("42", ASTType.INTEGER_LITERAL),
        ("3.14", ASTType.FLOAT_LITERAL),
        ("'hi'", ASTType.STRING_LITERAL),
        ("true", ASTType.BOOLEAN_LITERAL),
        ("false", ASTType.BOOLEAN_LITERAL),
        ("...", ASTType.ELLIPSIS_LITERAL),
        ("none", ASTType.NONE_LITERAL),
    ],
)
def test_literal_parses(
    parse: Callable[[str], dict[str, Any]],
    literal: str,
    value_type: ASTType,
) -> None:
    ast = parse(f"fn main() -> none:\n    let x = {literal}\n")
    assert find_first(ast, value_type) is not None


@pytest.mark.parametrize(
    "int_value",
    ["0", "1", "42", "100", "1_000", "1_2_3_4", "123456789"],
)
def test_integer_literal_forms_parse(
    parse: Callable[[str], dict[str, Any]],
    int_value: str,
) -> None:
    ast = parse(f"fn main() -> none:\n    let x = {int_value}\n")
    literal = find_first(ast, ASTType.INTEGER_LITERAL)
    assert literal is not None
    assert literal.value == int_value


@pytest.mark.parametrize(
    "float_value",
    ["1.0", "0.5", ".5", "1.5", "1e3", "1e-3", "1.0e+3", "1.5e0"],
)
def test_float_literal_forms_parse(
    parse: Callable[[str], dict[str, Any]],
    float_value: str,
) -> None:
    ast = parse(f"fn main() -> none:\n    let x = {float_value}\n")
    literal = find_first(ast, ASTType.FLOAT_LITERAL)
    assert literal is not None
    assert literal.value == float_value


@pytest.mark.parametrize(
    "complex_value",
    ["1i", "1+2i", "1-2i", "10i", "0+0i"],
)
def test_complex_literal_forms_parse(
    parse: Callable[[str], dict[str, Any]],
    complex_value: str,
) -> None:
    ast = parse(f"fn main() -> none:\n    let x = {complex_value}\n")
    assert find_first(ast, ASTType.COMPLEX_LITERAL) is not None


@pytest.mark.parametrize(
    "literal, child_type",
    [
        ("-123", ASTType.INTEGER_LITERAL),
        ("-3.14", ASTType.FLOAT_LITERAL),
    ],
)
def test_negative_literal_forms_parse_as_unary_expression(
    parse: Callable[[str], dict[str, Any]],
    literal: str,
    child_type: ASTType,
) -> None:
    ast = parse(f"fn main() -> none:\n    let x = {literal}\n")
    unary = find_first(ast, ASTType.UNARY_EXPRESSION)
    assert unary is not None
    assert unary.children[0].type == child_type


# ----- Type annotations -----


@pytest.mark.parametrize(
    "annotation",
    [
        "int32",
        "int64",
        "int8",
        "float32",
        "float64",
        "complex",
        "bool",
        "string",
        "object",
        "callable",
        "byte",
        "none",
        "ellipsis",
    ],
)
def test_annotation_recognized(
    parse: Callable[[str], dict[str, Any]],
    annotation: str,
) -> None:
    ast = parse(f"fn main() -> none:\n    let x: {annotation} = none\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 1
    assert decls[0].value.var_type == annotation.upper()


# ----- Function call forms -----


@pytest.mark.parametrize(
    "call, expected_count",
    [
        ("f()", 1),
        ("f(1)", 1),
        ("f(1, 2, 3)", 1),
        ("f(g())", 2),
        ("f(g(1), h(2, 3))", 3),
    ],
)
def test_call_expression_count(
    parse: Callable[[str], dict[str, Any]],
    call: str,
    expected_count: int,
) -> None:
    ast = parse(f"fn main() -> none:\n    let x = {call}\n")
    calls = find_all(ast, ASTType.CALL_EXPRESSION)
    assert len(calls) == expected_count


# ----- Control flow -----


@pytest.mark.parametrize(
    "body",
    [
        "let x: int32 = 1",
        "return 0",
        "if a:\n            let x: int32 = 1",
    ],
)
def test_loop_body_parses(
    parse: Callable[[str], dict[str, Any]],
    body: str,
) -> None:
    src = f"fn main() -> none:\n    loop:\n        {body}\n"
    ast = parse(src)
    assert find_first(ast, ASTType.LOOP_STATEMENT) is not None


# ----- String template segments -----


@pytest.mark.parametrize(
    "template, expected_template",
    [
        ("`hello`", True),
        ("`hello {name}`", True),
        ("`{x}`", True),
        ("`{x} {y}`", True),
    ],
)
def test_string_template_parses(
    parse: Callable[[str], dict[str, Any]],
    template: str,
    expected_template: bool,
) -> None:
    ast = parse(f"fn main() -> none:\n    let s: string = {template}\n")
    assert (find_first(ast, ASTType.STRING_TEMPLATE) is not None) == expected_template


@pytest.mark.parametrize("kw", ["lambda", "LAMBDA", "λ", "Λ"])
def test_lambda_keyword_forms_parse(
    parse: Callable[[str], dict[str, Any]],
    kw: str,
) -> None:
    ast = parse(f"fn main() -> none:\n    let f: callable = {kw} x => x\n")
    assert find_first(ast, ASTType.LAMBDA_EXPRESSION) is not None


@pytest.mark.xfail(reason="lambda typed parameter syntax differs from lexer-covered syntax")
def test_lambda_typed_parameter_form_parse(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> none:\n    let add: callable = lambda a: int32, b: int32 -> int32: a + b\n")
    assert find_first(ast, ASTType.LAMBDA_EXPRESSION) is not None


@pytest.mark.xfail(reason="lexer emits operator but parser does not implement this grammar yet")
@pytest.mark.parametrize(
    "op",
    ["+=", "-=", "*=", "/=", "//=", "**=", "%=", "&=", "|=", "^=", "<<=", ">>=", ":="],
)
def test_reserved_assignment_operator_parse_gap(
    parse: Callable[[str], dict[str, Any]],
    op: str,
) -> None:
    parse(f"fn main() -> none:\n    x {op} y\n")


@pytest.mark.xfail(reason="lexer emits operator but parser does not implement this grammar yet")
@pytest.mark.parametrize("op", ["&", "|", "^", "~", "@"])
def test_reserved_expression_operator_parse_gap(
    parse: Callable[[str], dict[str, Any]],
    op: str,
) -> None:
    parse(f"fn main() -> none:\n    let x = a {op} b\n")


# ----- Numeric edge cases -----


@pytest.mark.parametrize(
    "int_value",
    [
        "0",
        "1",
        "123",
        "123456789",
        "2147483647",
        "1_000_000",
    ],
)
def test_integer_literal_value(
    parse: Callable[[str], dict[str, Any]],
    int_value: str,
) -> None:
    ast = parse(f"fn main() -> none:\n    let x = {int_value}\n")
    literal = find_first(ast, ASTType.INTEGER_LITERAL)
    assert literal is not None
    assert literal.value == int_value


@pytest.mark.parametrize(
    "float_value",
    [
        "1.0",
        "0.5",
        ".5",
        "1e3",
        "1e-3",
        "1.0e+3",
    ],
)
def test_float_literal_value(
    parse: Callable[[str], dict[str, Any]],
    float_value: str,
) -> None:
    ast = parse(f"fn main() -> none:\n    let x = {float_value}\n")
    literal = find_first(ast, ASTType.FLOAT_LITERAL)
    assert literal is not None
    assert literal.value == float_value


# ----- Function keyword aliases (§12.2) -----


@pytest.mark.parametrize("spelling", ["fn", "FN", "function", "FUNCTION"])
def test_function_keyword_spelling_parses(
    parse: Callable[[str], dict[str, Any]],
    spelling: str,
) -> None:
    ast = parse(f"{spelling} main() -> none:\n    let x: int32 = 1\n")
    assert find_first(ast, ASTType.MAIN_DECLARATION) is not None


# ----- int alias resolves to int32 (§12.5) -----


@pytest.mark.parametrize("annotation", ["int", "Int", "INT", "int32", "Int32", "INT32"])
def test_int_alias_resolves_to_int32(
    parse: Callable[[str], dict[str, Any]],
    annotation: str,
) -> None:
    ast = parse(f"fn main() -> none:\n    let x: {annotation} = 1\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 1
    assert decls[0].value.var_type == TokenAnnotationTypes.INT32


# ----- float alias resolves to float32 (§12.5) -----


@pytest.mark.parametrize("annotation", ["float", "Float", "FLOAT", "float32"])
def test_float_alias_resolves_to_float32(
    parse: Callable[[str], dict[str, Any]],
    annotation: str,
) -> None:
    ast = parse(f"fn main() -> none:\n    let x: {annotation} = 1.0\n")
    decls = find_all(ast, ASTType.VARIABLE_DECLARATION)
    assert len(decls) == 1
    assert decls[0].value.var_type == TokenAnnotationTypes.FLOAT32
