"""Parametrized lexer tests covering operators, keywords, literals, and layout."""

from typing import Any, Callable

import pytest

from src.lexer import (
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenKeywordSpecial,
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
        "object",
        "callable",
        "byte",
        "none",
        "ellipsis",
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
    types = token_types(lex(f"let x = {delim_token.value}"))
    assert delim_token in types


# ----- Lambda keyword forms -----


@pytest.mark.parametrize("kw", ["lambda", "LAMBDA"])
def test_lambda_keyword(kw: str, lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex(f"let f = {kw} x => x"))
    assert TokenKeyword.LAMBDA in types


@pytest.mark.parametrize("sym", ["λ", "Λ"])
def test_lambda_special_symbol(sym: str, lex: Callable[[str], list[Any]]) -> None:
    toks = lex(f"let f = {sym} x => x")
    assert any(t.type.name == "LAMBDA_SPECIAL" for t in toks)


# ----- Layout structure -----


@pytest.mark.parametrize(
    "source, indents, newlines",
    [
        ("fn main() -> none:\n    let x = 1\n", 1, 2),
        (
            "fn main() -> none:\n    if a:\n        let x = 1\n    else:\n        let y = 2\n",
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
