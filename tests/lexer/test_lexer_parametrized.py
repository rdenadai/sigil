"""Parametrized lexer tests covering operators, keywords, literals, and layout."""

from typing import Any, Callable

import pytest

from src.lexer import (
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenLiteral,
    TokenOperator,
)

from conftest import token_types


# ----- Keyword recognition -----


@pytest.mark.parametrize(
    "keyword, expected",
    [
        ("let", TokenKeyword.LET),
        ("const", TokenKeyword.CONST),
        ("fn", TokenKeyword.FN),
        ("class", TokenKeyword.CLASS),
        ("if", TokenKeyword.IF),
        ("else", TokenKeyword.ELSE),
        ("loop", TokenKeyword.LOOP),
        ("for", TokenKeyword.FOR),
        ("return", TokenKeyword.RETURN),
        ("match", TokenKeyword.MATCH),
        ("any", TokenKeyword.ANY),
        ("all", TokenKeyword.ALL),
        ("unit", TokenKeyword.UNIT),
        ("self", TokenKeyword.SELF),
        ("true", TokenLiteral.BOOLEAN),
        ("false", TokenLiteral.BOOLEAN),
    ],
)
def test_keyword_or_literal_token(
    lex: Callable[[str], list[Any]],
    keyword: str,
    expected: Any,
) -> None:
    types = token_types(lex(keyword))
    assert expected in types


# ----- Annotation types -----


@pytest.mark.parametrize(
    "annotation",
    [
        "int8",
        "int32",
        "int64",
        "float32",
        "float64",
        "complex",
        "bool",
        "string",
        "Object",
        "Callable",
        "byte",
        "None",
        "Ellipsis",
    ],
)
def test_annotation_token(
    lex: Callable[[str], list[Any]],
    annotation: str,
) -> None:
    types = token_types(lex(f"let x: {annotation}"))
    annotation_member = getattr(TokenAnnotationTypes, annotation.upper(), None)
    assert annotation_member in types or any(t.name == annotation.upper() for t in types)


# ----- Operator pairs -----


@pytest.mark.parametrize(
    "op_token",
    [
        TokenOperator.PLUS,
        TokenOperator.MINUS,
        TokenOperator.MULTIPLY,
        TokenOperator.DIVIDE,
        TokenOperator.MOD,
        TokenOperator.FLOOR_DIV,
        TokenOperator.POWER,
        TokenOperator.EQUAL,
        TokenOperator.EQUAL_EQUAL,
        TokenOperator.NOT_EQUAL,
        TokenOperator.LESS,
        TokenOperator.LESS_EQUAL,
        TokenOperator.GREATER,
        TokenOperator.GREATER_EQUAL,
        TokenOperator.AND_EQUAL,
        TokenOperator.OR_EQUAL,
        TokenOperator.XOR_EQUAL,
        TokenOperator.SHIFT_LEFT,
        TokenOperator.SHIFT_RIGHT,
    ],
)
def test_operator_emitted(lex: Callable[[str], list[Any]], op_token: Any) -> None:
    types = token_types(lex(f"let x = a {op_token.value} b"))
    assert op_token in types


# ----- Multi-character operator longest match -----


@pytest.mark.parametrize(
    "text, expected_token",
    [
        ("**=", TokenOperator.POWER_EQUAL),
        ("//=", TokenOperator.FLOOR_DIV_EQUAL),
        ("*=", TokenOperator.MULTIPLY_EQUAL),
        ("/=", TokenOperator.DIV_EQUAL),
        ("%=", TokenOperator.MOD_EQUAL),
        ("+=", TokenOperator.PLUS_EQUAL),
        ("-=", TokenOperator.MINUS_EQUAL),
        ("==", TokenOperator.EQUAL_EQUAL),
        ("!=", TokenOperator.NOT_EQUAL),
        ("<=", TokenOperator.LESS_EQUAL),
        (">=", TokenOperator.GREATER_EQUAL),
        ("->", TokenOperator.ARROW),
        ("=>", TokenOperator.DOUBLE_ARROW),
        (":=", TokenOperator.WALRUS),
        ("|>", TokenOperator.PIPE),
        ("<<=", TokenOperator.SHIFT_LEFT_EQUAL),
        (">>=", TokenOperator.SHIFT_RIGHT_EQUAL),
    ],
)
def test_longest_operator_wins(
    lex: Callable[[str], list[Any]],
    text: str,
    expected_token: Any,
) -> None:
    types = token_types(lex(f"let x = {text} y"))
    assert expected_token in types


# ----- Delimiters -----


@pytest.mark.parametrize(
    "delim_token",
    [
        TokenDelimiter.LPAREN,
        TokenDelimiter.RPAREN,
        TokenDelimiter.LBRACE,
        TokenDelimiter.RBRACE,
        TokenDelimiter.LBRACKET,
        TokenDelimiter.RBRACKET,
        TokenDelimiter.COMMA,
        TokenDelimiter.SEMICOLON,
        TokenDelimiter.COLON,
        TokenDelimiter.DOT,
        TokenDelimiter.BACKSTICK,
    ],
)
def test_delimiter_emitted(lex: Callable[[str], list[Any]], delim_token: Any) -> None:
    if delim_token is TokenDelimiter.BACKSTICK:
        source = "let x = ``"
    elif delim_token is TokenDelimiter.DOT:
        # DOT requires a following identifier (member access); the lexer
        # rejects a trailing/standalone dot.
        source = "let x = a.b"
    else:
        source = f"let x = {delim_token.value}"
    types = token_types(lex(source))
    assert delim_token in types


# ----- Lambda keyword forms -----


@pytest.mark.parametrize("kw", ["lambda"])
def test_lambda_keyword(kw: str, lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex(f"let f = {kw} x => x"))
    assert TokenKeyword.LAMBDA in types


@pytest.mark.parametrize("sym", ["λ", "Λ"])
def test_lambda_special_symbol(sym: str, lex: Callable[[str], list[Any]]) -> None:
    toks = lex(f"let f = {sym} x => x")
    assert any(t.type.name == "LAMBDA_SPECIAL" for t in toks)


@pytest.mark.parametrize(
    "symbol, expected",
    [
        ("∈", TokenKeyword.IN),
        ("∧", TokenKeyword.AND),
        ("∨", TokenKeyword.OR),
        ("¬", TokenKeyword.NOT),
        ("∃", TokenKeyword.ANY),
        ("∀", TokenKeyword.ALL),
    ],
)
def test_math_symbols_alias_keywords(symbol: str, expected: Any, lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex(f"let value = {symbol} x"))
    assert expected in types


# ----- Layout structure -----


@pytest.mark.parametrize(
    "source, indents, newlines",
    [
        ("fn main() -> None:\n    let x = 1\n", 1, 2),
        (
            "fn main() -> None:\n    if a:\n        let x = 1\n    else:\n        let y = 2\n",
            3,
            5,
        ),
    ],
)
def test_indent_and_newline_counts(
    lex: Callable[[str], list[Any]],
    source: str,
    indents: int,
    newlines: int,
) -> None:
    types = token_types(lex(source))
    assert types.count(TokenIndentation.INDENT) == indents
    assert types.count(TokenIndentation.NEWLINE) == newlines


# ----- Integer literal forms -----


@pytest.mark.parametrize(
    "int_value",
    ["0", "1", "42", "100", "1_000", "1_2_3_4", "123456789"],
)
def test_integer_literal_emitted(
    lex: Callable[[str], list[Any]],
    int_value: str,
) -> None:
    toks = lex(f"let x = {int_value}")
    int_token = next(t for t in toks if t.type == TokenLiteral.INTEGER)
    assert int_token.value == int_value


# ----- Float literal forms -----


@pytest.mark.parametrize(
    "float_value",
    ["1.0", "0.5", ".5", "1.5", "1e3", "1e-3", "1.0e+3", "1.5e0"],
)
def test_float_literal_emitted(
    lex: Callable[[str], list[Any]],
    float_value: str,
) -> None:
    types = token_types(lex(f"let x = {float_value}"))
    assert TokenLiteral.FLOAT in types


# ----- Complex literal forms -----


@pytest.mark.parametrize(
    "complex_value",
    ["1i", "1+2i", "1-2i", "-1+2i", "10i", "0+0i"],
)
def test_complex_literal_emitted(
    lex: Callable[[str], list[Any]],
    complex_value: str,
) -> None:
    types = token_types(lex(f"let x = {complex_value}"))
    assert TokenLiteral.COMPLEX in types


# ----- Function declarations -----


def test_function_declaration_tokens(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("fn sum(x, y: int32) -> int32:\n    return x + y\n"))
    for expected in [
        TokenKeyword.FN,
        TokenDelimiter.LPAREN,
        TokenDelimiter.COMMA,
        TokenDelimiter.COLON,
        TokenAnnotationTypes.INT32,
        TokenDelimiter.RPAREN,
        TokenOperator.ARROW,
        TokenKeyword.RETURN,
    ]:
        assert expected in types


def test_function_without_params_tokens(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("fn get_five() -> int32:\n    return 5\n"))
    assert TokenDelimiter.LPAREN in types
    assert TokenDelimiter.RPAREN in types
    assert TokenOperator.ARROW in types
    assert TokenAnnotationTypes.INT32 in types
    assert TokenKeyword.RETURN in types
    assert TokenLiteral.INTEGER in types


def test_main_return_type_tokens(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("fn main() -> None:\n    let x = 1\n"))
    assert TokenKeyword.MAIN in types
    assert TokenOperator.ARROW in types
    assert TokenAnnotationTypes.NONE in types


# ----- Call expressions -----


@pytest.mark.parametrize(
    "call, commas, has_dot",
    [
        ("foo()", 0, False),
        ("foo(1)", 0, False),
        ("foo(1, 2, 3)", 2, False),
        ("foo(bar(1), 2 + 3)", 1, False),
        ("obj.method(1, 2)", 1, True),
    ],
)
def test_call_expression_token_forms(
    lex: Callable[[str], list[Any]],
    call: str,
    commas: int,
    has_dot: bool,
) -> None:
    types = token_types(lex(f"fn main() -> None:\n    let x = {call}\n"))
    assert TokenDelimiter.LPAREN in types
    assert TokenDelimiter.RPAREN in types
    assert types.count(TokenDelimiter.COMMA) == commas
    assert (TokenDelimiter.DOT in types) == has_dot


# ----- Assignment & member access -----


def test_assignment_tokens(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("fn main() -> None:\n    x = 1\n"))
    assert TokenIdentifier.IDENTIFIER in types
    assert TokenOperator.EQUAL in types
    assert TokenLiteral.INTEGER in types


def test_member_assignment_tokens(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("fn main() -> None:\n    self.age = 1\n"))
    assert TokenKeyword.SELF in types
    assert TokenDelimiter.DOT in types
    assert TokenOperator.EQUAL in types


def test_member_access_chain_tokens(lex: Callable[[str], list[Any]]) -> None:
    toks = lex("let x = a.b.c")
    idents = [t for t in toks if t.type == TokenIdentifier.IDENTIFIER]
    assert [t.value for t in idents] == ["x", "a", "b", "c"]
    assert token_types(toks).count(TokenDelimiter.DOT) == 2


def test_nested_member_call_tokens(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("let x = a.b().c"))
    assert TokenDelimiter.DOT in types
    assert TokenDelimiter.LPAREN in types
    assert TokenDelimiter.RPAREN in types


# ----- Control flow -----


def test_else_if_tokens(lex: Callable[[str], list[Any]]) -> None:
    src = "fn main() -> None:\n    if a:\n        let x = 1\n    else if b:\n        let y = 2\n"
    types = token_types(lex(src))
    assert TokenKeyword.IF in types
    assert TokenKeyword.ELSE in types
    assert types.count(TokenIndentation.INDENT) == 3
    assert types.count(TokenIndentation.DEDENT) == 3


def test_for_in_tokens(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("fn main() -> None:\n    for x in items:\n        let z = 1\n"))
    assert TokenKeyword.FOR in types
    assert TokenKeyword.IN in types
    assert TokenDelimiter.COLON in types


def test_loop_tokens(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("fn main() -> None:\n    loop:\n        let x = 1\n"))
    assert TokenKeyword.LOOP in types
    assert TokenDelimiter.COLON in types


def test_loop_with_condition_tokens(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("fn main() -> None:\n    loop x > 0:\n        let x = 1\n"))
    assert TokenKeyword.LOOP in types
    assert TokenOperator.GREATER in types
    assert TokenLiteral.INTEGER in types


@pytest.mark.parametrize(
    "source, questions, colons",
    [
        ("let z = a ? 1 : 2", 1, 1),
        ("let z = a ? b ? 1 : 2 : 3", 2, 2),
    ],
)
def test_ternary_tokens(
    lex: Callable[[str], list[Any]],
    source: str,
    questions: int,
    colons: int,
) -> None:
    types = token_types(lex(source))
    assert types.count(TokenOperator.QUESTION) == questions
    assert types.count(TokenDelimiter.COLON) == colons


# ----- Classes -----


def test_class_attribute_tokens(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("class Person:\n    pub name: string = 'Bob'\n"))
    assert TokenKeyword.CLASS in types
    assert TokenKeyword.PUB in types
    assert TokenAnnotationTypes.STRING in types
    assert TokenLiteral.STRING in types


def test_static_const_class_attribute_tokens(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("class Config:\n    static const PI: float32 = 3.14\n"))
    assert TokenKeyword.STATIC in types
    assert TokenKeyword.CONST in types
    assert TokenAnnotationTypes.FLOAT32 in types
    assert TokenLiteral.FLOAT in types


def test_class_method_tokens(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("class Person:\n    pub fn birthday():\n        let age: int32 = 1\n"))
    assert TokenKeyword.CLASS in types
    assert TokenKeyword.PUB in types
    assert TokenKeyword.FN in types
    assert types.count(TokenIndentation.INDENT) == 2


def test_typed_custom_class_variable_tokens(lex: Callable[[str], list[Any]]) -> None:
    src = "class Person:\n    pub name: string = 'Bob'\n\nfn main() -> None:\n    let p: Person = Person()\n"
    toks = lex(src)
    idents = [t.value for t in toks if t.type == TokenIdentifier.IDENTIFIER]
    assert "Person" in idents


def test_self_assignment_tokens(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(
        lex("class Person:\n    pub age: int32 = 0\n    fn birthday():\n        self.age = self.age + 1\n")
    )
    assert TokenKeyword.SELF in types
    assert TokenDelimiter.DOT in types
    assert TokenOperator.EQUAL in types
    assert TokenOperator.PLUS in types


# ----- Keywords with parser gaps (lexer emits tokens even when parser cannot) -----


def test_import_tokens(lex: Callable[[str], list[Any]]) -> None:
    toks = lex("import foo\n")
    assert TokenKeyword.IMPORT in token_types(toks)
    assert any(t.value == "foo" for t in toks if t.type == TokenIdentifier.IDENTIFIER)


def test_match_tokens(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("match x:\n    1 -> 0\n"))
    assert TokenKeyword.MATCH in types
    assert TokenOperator.ARROW in types


def test_bare_return_tokens(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("fn main() -> None:\n    return\n"))
    assert TokenKeyword.RETURN in types


@pytest.mark.parametrize("kw", [TokenKeyword.BREAK, TokenKeyword.CONTINUE])
def test_break_continue_tokens(lex: Callable[[str], list[Any]], kw: Any) -> None:
    types = token_types(lex(f"fn main() -> None:\n    loop:\n        {kw.name.lower()}\n"))
    assert kw in types


# ----- Function keyword aliases (§12.2) -----


@pytest.mark.parametrize("spelling", ["fn", "function"])
def test_function_keyword_spelling_emits_fn_token(
    lex: Callable[[str], list[Any]],
    spelling: str,
) -> None:
    types = token_types(lex(f"{spelling} main() -> None:\n    return\n"))
    assert TokenKeyword.FN in types


@pytest.mark.parametrize("spelling", ["FN", "Fn", "FUNCTION", "Function"])
def test_function_keyword_wrong_case_rejected(
    lex: Callable[[str], list[Any]],
    spelling: str,
) -> None:
    with pytest.raises(ExceptionGroup) as excinfo:
        lex(f"{spelling} main() -> None:\n    return\n")
    assert any("Invalid casing for reserved word" in str(e) for e in excinfo.value.exceptions)


# ----- int alias (§12.5) -----


@pytest.mark.parametrize("annotation", ["int", "int32"])
def test_int_annotation_aliases_emit_int32(
    lex: Callable[[str], list[Any]],
    annotation: str,
) -> None:
    types = token_types(lex(f"let x: {annotation} = 1"))
    assert TokenAnnotationTypes.INT32 in types


@pytest.mark.parametrize("annotation", ["Int", "INT", "INt", "Int32", "INT32"])
def test_int_annotation_wrong_case_rejected(
    lex: Callable[[str], list[Any]],
    annotation: str,
) -> None:
    with pytest.raises(ExceptionGroup) as excinfo:
        lex(f"let x: {annotation} = 1")
    assert any("Invalid casing for reserved word" in str(e) for e in excinfo.value.exceptions)


# ----- float alias (§12.5) -----


@pytest.mark.parametrize("annotation", ["float", "float32"])
def test_float_annotation_aliases_emit_float32(
    lex: Callable[[str], list[Any]],
    annotation: str,
) -> None:
    types = token_types(lex(f"let x: {annotation} = 1.0"))
    assert TokenAnnotationTypes.FLOAT32 in types


@pytest.mark.parametrize("annotation", ["Float", "FLOAT", "Float32", "FLOAT32"])
def test_float_annotation_wrong_case_rejected(
    lex: Callable[[str], list[Any]],
    annotation: str,
) -> None:
    with pytest.raises(ExceptionGroup) as excinfo:
        lex(f"let x: {annotation} = 1.0")
    assert any("Invalid casing for reserved word" in str(e) for e in excinfo.value.exceptions)


# ----- Collection annotations (§12.6) -----


@pytest.mark.parametrize(
    "annotation, expected",
    [
        ("array", TokenAnnotationTypes.ARRAY),
        ("list", TokenAnnotationTypes.LIST),
        ("tuple", TokenAnnotationTypes.TUPLE),
        ("set", TokenAnnotationTypes.SET),
        ("map", TokenAnnotationTypes.MAP),
    ],
)
def test_collection_annotation_emitted(
    lex: Callable[[str], list[Any]],
    annotation: str,
    expected: Any,
) -> None:
    types = token_types(lex(f"let x: {annotation}[int] = None"))
    assert expected in types


@pytest.mark.parametrize(
    "annotation",
    ["Array", "ARRAY", "List", "LIST", "Tuple", "TUPLE", "Set", "SET", "Map", "MAP"],
)
def test_collection_annotation_wrong_case_rejected(
    lex: Callable[[str], list[Any]],
    annotation: str,
) -> None:
    with pytest.raises(ExceptionGroup) as excinfo:
        lex(f"let x: {annotation}[int] = None")
    assert any("Invalid casing for reserved word" in str(e) for e in excinfo.value.exceptions)


@pytest.mark.parametrize(
    "source",
    [
        "let x: list[array[int32]] = None\n",
        "let x: list[map[int32, string]] = None\n",
        "let x: tuple[array[int32], map[int32, string], list[bool]] = None\n",
    ],
)
def test_generic_annotation_nested_and_multiarg(
    lex: Callable[[str], list[Any]],
    source: str,
) -> None:
    """Nested and multi-arg generic annotations tokenize as expected
    (lexer just emits the bracket/identifier punctuation; the parser
    binds it into a generic type)."""
    types = token_types(lex(source))
    assert TokenAnnotationTypes.LIST in types
    assert TokenDelimiter.LBRACKET in types
    assert TokenDelimiter.RBRACKET in types
    if "[" in source and "," in source:
        assert TokenDelimiter.COMMA in types


@pytest.mark.parametrize("source", ["c ?.5:1.5", "c ? .5 : 1.5"])
def test_ternary_with_leading_dot_float_is_not_safe_access(lex: Callable[[str], list[Any]], source: str) -> None:
    """Coverage program: docs/examples/02-intermediate/18-destructuring.sl."""
    types = token_types(lex(source))
    assert TokenOperator.QUESTION in types
    assert TokenOperator.SAFE_DOT not in types
    assert TokenOperator.SAFE_DOT in token_types(lex("c?.value"))
