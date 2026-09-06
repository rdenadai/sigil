from typing import Any, Callable

import pytest

from src.lexer import (
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenKeywordSpecial,
    TokenLiteral,
    TokenOperator,
)

from conftest import token_types


# ----- Operator matching -----


@pytest.mark.parametrize(
    "source, expected_op",
    [
        ("let x = a **= b", TokenOperator.POWER_EQUAL),
        ("let x = a //= b", TokenOperator.FLOOR_DIV_EQUAL),
        ("let x = a >>= b", TokenOperator.SHIFT_RIGHT_EQUAL),
        ("let x = a <<= b", TokenOperator.SHIFT_LEFT_EQUAL),
        ("let x = a -> b", TokenOperator.ARROW),
        ("let x = a => b", TokenOperator.DOUBLE_ARROW),
        ("let x = a |> b", TokenOperator.PIPE),
        ("let x = a == b", TokenOperator.EQUAL_EQUAL),
        ("let x = a != b", TokenOperator.NOT_EQUAL),
        ("let x = a <= b", TokenOperator.LESS_EQUAL),
        ("let x = a >= b", TokenOperator.GREATER_EQUAL),
    ],
)
def test_longest_operator_match_wins(
    lex: Callable[[str], list[Any]],
    source: str,
    expected_op: Any,
) -> None:
    types = token_types(lex(source))
    assert expected_op in types


def test_ellipsis_tokenizes_as_single_literal(
    lex: Callable[[str], list[Any]],
) -> None:
    types = token_types(lex("let x = a ... b"))
    assert TokenLiteral.ELLIPSIS in types
    assert types.count(TokenDelimiter.DOT) == 0


@pytest.mark.parametrize(
    "op_token",
    [
        TokenOperator.PLUS,
        TokenOperator.MINUS,
        TokenOperator.MULTIPLY,
        TokenOperator.DIVIDE,
        TokenOperator.MOD,
        TokenOperator.EQUAL,
        TokenOperator.LESS,
        TokenOperator.GREATER,
        TokenOperator.QUESTION,
        TokenOperator.AT,
        TokenOperator.AMPERSAND,
        TokenOperator.BAR,
        TokenOperator.CARET,
        TokenOperator.TILDE,
    ],
)
def test_single_character_operators(
    lex: Callable[[str], list[Any]],
    op_token: Any,
) -> None:
    types = token_types(lex(f"let x = a {op_token.value} b"))
    assert op_token in types


# ----- Keyword / annotation case sensitivity -----


@pytest.mark.parametrize("kw", ["lambda"])
def test_lambda_keyword_case(kw: str, lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex(f"let f = {kw} x: int32 => x + 1"))
    assert TokenKeyword.LAMBDA in types


@pytest.mark.parametrize("sym", ["λ", "Λ"])
def test_lambda_special_symbols(sym: str, lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex(f"let f = {sym} x => x"))
    assert any(t.name == "LAMBDA_SPECIAL" for t in types) or TokenKeyword.LAMBDA in types


# ----- Comments -----


def test_hash_inside_string_is_not_comment(lex: Callable[[str], list[Any]]) -> None:
    toks = lex("let s = 'a # b not comment'")
    str_token = next(t for t in toks if t.type == TokenLiteral.STRING)
    assert "# b not comment" in str_token.value
    assert TokenIndentation.NEWLINE in token_types(toks)


def test_pipe_inside_string_is_not_operator(lex: Callable[[str], list[Any]]) -> None:
    toks = lex("let s = 'a |> b'")
    assert TokenOperator.PIPE not in token_types(toks)
    str_token = next(t for t in toks if t.type == TokenLiteral.STRING)
    assert "|> b" in str_token.value


def test_comment_after_code_stops_tokenization(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("let x = 1 # trailing comment\n"))
    assert TokenLiteral.INTEGER in types
    assert types[-2] == TokenIndentation.NEWLINE


# ----- Indentation & errors -----


def test_tabs_are_rejected(lex: Callable[[str], list[Any]]) -> None:
    from src.lexer.lexer import Lexer

    with pytest.raises(ExceptionGroup) as excinfo:
        Lexer(filename="tabs.sl", lines=["\tlet x = 1"]).tokenize()
    assert any("Tabs are not allowed" in str(e) for e in excinfo.value.exceptions)


def test_unknown_character_raises_syntax_error() -> None:
    from src.lexer.lexer import Lexer

    with pytest.raises(ExceptionGroup) as excinfo:
        Lexer(filename="bad.sl", lines=["let x = \\"]).tokenize()
    assert any("Unknown character" in str(e) for e in excinfo.value.exceptions)


def test_indent_dedent_for_nested_block(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(
        lex("fn main() -> none:\n    if true:\n        let x = 1\n")
    )
    assert TokenIndentation.INDENT in types
    assert types.count(TokenIndentation.INDENT) == 2
    assert types.count(TokenIndentation.DEDENT) == 2


def test_blank_lines_preserve_newline_without_indent_noise(
    lex: Callable[[str], list[Any]],
) -> None:
    types = token_types(lex("\n\nlet x = 1\n\n"))
    newlines = [i for i, t in enumerate(types) if t == TokenIndentation.NEWLINE]
    assert len(newlines) >= 2
    assert types[-1] == TokenIndentation.EOF


# ----- Numeric literals -----


@pytest.mark.parametrize(
    "int_value",
    ["0", "123", "456789", "2147483647", "1_000_000", "1_2_3"],
)
def test_integer_literals(int_value: str, lex: Callable[[str], list[Any]]) -> None:
    toks = lex(f"let x = {int_value}")
    int_token = next(t for t in toks if t.type == TokenLiteral.INTEGER)
    assert int_token.value == int_value


@pytest.mark.parametrize("bad", ["1000_", "1__00", "1_0_"])
def test_invalid_underscore_integer_rejected(
    bad: str, lex: Callable[[str], list[Any]]
) -> None:
    from src.lexer.lexer import Lexer

    lexer = Lexer(filename="bad.sl", lines=[f"let x = {bad}"])
    with pytest.raises(ExceptionGroup) as excinfo:
        lexer.tokenize()
    assert any("Invalid" in str(e) for e in excinfo.value.exceptions)


@pytest.mark.parametrize(
    "float_value", ["1.0", "0.5", ".5", "1e3", "1e-3", "1.0e+3"]
)
def test_float_forms_currently_supported(
    float_value: str, lex: Callable[[str], list[Any]]
) -> None:
    types = token_types(lex(f"let x = {float_value}"))
    assert TokenLiteral.FLOAT in types


@pytest.mark.parametrize("complex_value", ["1+2i", "1-2i", "3i"])
def test_complex_literal_form(
    complex_value: str, lex: Callable[[str], list[Any]]
) -> None:
    types = token_types(lex(f"let c = {complex_value}"))
    assert TokenLiteral.COMPLEX in types


# ----- String / template -----


def test_empty_string_literal(lex: Callable[[str], list[Any]]) -> None:
    toks = lex("let s = ''")
    str_token = next(t for t in toks if t.type == TokenLiteral.STRING)
    assert str_token.value == ""


def test_escaped_quote_in_string(lex: Callable[[str], list[Any]]) -> None:
    toks = lex(r"let s = 'a\'b'")
    str_token = next(t for t in toks if t.type == TokenLiteral.STRING)
    assert r"\'" in str_token.value or "'" in str_token.value


def test_string_template_simple_text_only(lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex("let s = `hello`"))
    assert any(t.name == "STRING_TEMPLATE" for t in types) or TokenLiteral.STRING_TEMPLATE in [
        getattr(t, "value", None) for t in types
    ]


def test_string_template_identifier_interpolation(
    lex: Callable[[str], list[Any]],
) -> None:
    types = token_types(lex("let s = `hello {name}`"))
    assert TokenDelimiter.BACKSTICK in types


def test_string_template_escaped_braces_are_text(
    lex: Callable[[str], list[Any]],
) -> None:
    toks = lex(r"let s = `\{name\}`")
    str_token = next((t for t in toks if t.type.name == "STRING_TEMPLATE"), None)
    assert str_token is not None
    assert r"\{name\}" in str_token.value


# ----- Known bugs (xfail) -----


@pytest.mark.xfail(reason="H6: empty float exponent currently accepted")
@pytest.mark.parametrize("bad", ["1e", "1.5e", ".5e", "1.e"])
def test_empty_float_exponent_rejected(bad: str) -> None:
    from src.lexer.lexer import Lexer

    lexer = Lexer(filename="bad.sl", lines=[f"let x = {bad}"])
    lexer.tokenize()
    assert any("exponent" in str(e).lower() for e in lexer._errors) or any(
        "Invalid" in str(e) for e in lexer._errors
    )


@pytest.mark.parametrize(
    "bad",
    ["1e+", "1.5e+", "1e+5e", "1abc", "2_", "0o9", "0b102", "0xZZ"],
)
def test_malformed_numeric_literal_reports_numeric_error(bad: str) -> None:
    from src.lexer.lexer import Lexer

    with pytest.raises(ExceptionGroup) as excinfo:
        Lexer(filename="bad.sl", lines=[f"let x = {bad}"]).tokenize()
    assert any("Invalid numeric literal" in str(e) for e in excinfo.value.exceptions)


def test_hex_literal_not_split() -> None:
    from src.lexer.lexer import Lexer

    toks = Lexer(filename="bad.sl", lines=["let x = 0x1F"]).tokenize()
    integer_tokens = [t for t in toks if t.type == TokenLiteral.INTEGER]
    assert len(integer_tokens) == 1
    assert integer_tokens[0].value == "0x1F"


def test_binary_literal_not_split() -> None:
    from src.lexer.lexer import Lexer

    toks = Lexer(filename="bad.sl", lines=["let x = 0b101"]).tokenize()
    integer_tokens = [t for t in toks if t.type == TokenLiteral.INTEGER]
    assert len(integer_tokens) == 1
    assert integer_tokens[0].value == "0b101"


def test_octal_literal_not_split() -> None:
    from src.lexer.lexer import Lexer

    toks = Lexer(filename="bad.sl", lines=["let x = 0o77"]).tokenize()
    integer_tokens = [t for t in toks if t.type == TokenLiteral.INTEGER]
    assert len(integer_tokens) == 1
    assert integer_tokens[0].value == "0o77"


@pytest.mark.xfail(reason="H7: nested interpolation drops outer expression")
def test_nested_interpolation_preserves_outer_expression() -> None:
    from src.lexer.lexer import Lexer

    src = "let s = `a {b {c}} d`"
    lexer = Lexer(filename="nested.sl", lines=[src])
    toks = lexer.tokenize()
    ident_tokens = [t for t in toks if t.type.name == "IDENTIFIER"]
    assert {t.value for t in ident_tokens} >= {"b", "c"}


@pytest.mark.xfail(reason="H8: backtick inside interpolation closes outer template")
def test_backtick_inside_interpolation_does_not_close_template() -> None:
    from src.lexer.lexer import Lexer

    src = "let s = `outer { `inner {a}` }`"
    lexer = Lexer(filename="bt.sl", lines=[src])
    toks = lexer.tokenize()
    backticks = [t for t in toks if t.type == TokenDelimiter.BACKTICK]
    assert len(backticks) == 2


def test_unterminated_string_reports_single_error() -> None:
    from src.lexer.lexer import Lexer

    with pytest.raises(ExceptionGroup) as excinfo:
        Lexer(filename="bad.sl", lines=["let x = 'hello"]).tokenize()
    assert len(excinfo.value.exceptions) == 1
    assert "Unterminated string literal" in str(excinfo.value.exceptions[0])


def test_empty_unterminated_string_reports_single_error() -> None:
    """``let x = '`` (single quote then end of line) reports exactly one error."""
    from src.lexer.lexer import Lexer

    with pytest.raises(ExceptionGroup) as excinfo:
        Lexer(filename="bad.sl", lines=["let x = '"]).tokenize()
    assert len(excinfo.value.exceptions) == 1
    assert "Unterminated string literal" in str(excinfo.value.exceptions[0])


def test_unterminated_string_does_not_shadow_following_lines() -> None:
    """The error stays scoped to its line; the rest of the file is still parsed."""
    from src.lexer.lexer import Lexer

    with pytest.raises(ExceptionGroup) as excinfo:
        Lexer(
            filename="bad.sl",
            lines=["let x = 'unterminated", "let y = 1"],
        ).tokenize()
    assert len(excinfo.value.exceptions) == 1
    assert "Unterminated string literal" in str(excinfo.value.exceptions[0])


def test_unterminated_string_with_trailing_escape() -> None:
    """A trailing ``\\`` before EOF still reports one unterminated-string error."""
    from src.lexer.lexer import Lexer

    with pytest.raises(ExceptionGroup) as excinfo:
        Lexer(filename="bad.sl", lines=[r"let x = 'abc\\"]).tokenize()
    assert len(excinfo.value.exceptions) == 1
    assert "Unterminated string literal" in str(excinfo.value.exceptions[0])


def test_unterminated_string_at_column_zero() -> None:
    """``'hello`` with no surrounding expression still reports exactly one error."""
    from src.lexer.lexer import Lexer

    with pytest.raises(ExceptionGroup) as excinfo:
        Lexer(filename="bad.sl", lines=["'hello"]).tokenize()
    assert len(excinfo.value.exceptions) == 1
    assert "Unterminated string literal" in str(excinfo.value.exceptions[0])


def test_multiple_unterminated_strings_each_reported_once() -> None:
    """Each unterminated string on a distinct line produces exactly one error."""
    from src.lexer.lexer import Lexer

    with pytest.raises(ExceptionGroup) as excinfo:
        Lexer(
            filename="bad.sl",
            lines=[
                "let a = 'one",
                "let b = 'two",
                "let c = 'three",
            ],
        ).tokenize()
    assert len(excinfo.value.exceptions) == 3
    assert all("Unterminated string literal" in str(e) for e in excinfo.value.exceptions)


def test_terminated_string_still_parses_cleanly(lex: Callable[[str], list[Any]]) -> None:
    """Regression guard: a well-formed single-quoted string still tokenizes."""
    from src.lexer import TokenLiteral

    toks = lex("let s = 'hello world'")
    strings = [t.value for t in toks if t.type == TokenLiteral.STRING]
    assert strings == ["hello world"]


def test_terminated_string_with_escaped_quote(lex: Callable[[str], list[Any]]) -> None:
    """Regression guard: ``\\'`` is a literal quote inside the string."""
    from src.lexer import TokenLiteral

    toks = lex(r"let s = 'abc\' def'")
    strings = [t.value for t in toks if t.type == TokenLiteral.STRING]
    assert strings == [r"abc\' def"]


# ----- H7+H8: string interpolation grammar -----


def test_nested_interpolation_braces_raise(lex) -> None:
    """H7: nested braces inside an interpolation body are rejected."""
    with pytest.raises(ExceptionGroup) as excinfo:
        lex("let s = `a {b {c}} d`")
    assert any("Nested braces" in str(e) for e in excinfo.value.exceptions)


def test_empty_interpolation_body_raises(lex) -> None:
    """H7: `{}` is an empty interpolation body and is rejected."""
    with pytest.raises(ExceptionGroup) as excinfo:
        lex("let s = `{}`")
    assert any("Empty interpolation" in str(e) for e in excinfo.value.exceptions)


def test_whitespace_only_interpolation_body_raises(lex) -> None:
    """H7: `{   }` (whitespace only) is rejected like `{}`."""
    with pytest.raises(ExceptionGroup) as excinfo:
        lex("let s = `{   }`")
    assert any("Empty interpolation" in str(e) for e in excinfo.value.exceptions)


def test_escape_inside_interpolation_body_raises(lex) -> None:
    """H7: `\\{` / `\\}` inside an interpolation body are not allowed."""
    with pytest.raises(ExceptionGroup) as excinfo:
        lex(r"let s = `{x \{}`")
    assert any("Escape not allowed" in str(e) for e in excinfo.value.exceptions)


def test_backtick_inside_interpolation_body_raises(lex) -> None:
    """H8: a backtick inside `{ ... }` would be a nested template and is invalid."""
    with pytest.raises(ExceptionGroup) as excinfo:
        lex("let s = `outer { `inner` }`")
    assert any("Backtick not allowed" in str(e) for e in excinfo.value.exceptions)


def test_escaped_braces_produce_literal_string(lex) -> None:
    """`\\{name\\}` tokenizes as one raw STRING `{name}`, no interpolation."""
    toks = lex(r"let s = `\{name\}`")
    strings = [t.value for t in toks if t.type == TokenLiteral.STRING]
    assert any(s == "{name}" for s in strings)
    assert not any(
        t.type == TokenIdentifier.IDENTIFIER and t.value == "name" for t in toks
    )


def test_escaped_outer_braces_around_interpolation(lex) -> None:
    """`\\{{name}\\}` is: raw `{`, interpolate `name`, raw `}`."""
    toks = lex(r"let s = `\{{name}\}`")
    strings = [t.value for t in toks if t.type == TokenLiteral.STRING]
    assert strings == ["{", "}"]
    assert any(
        t.value == "name" for t in toks if t.type == TokenIdentifier.IDENTIFIER
    )


def test_interpolation_body_is_expression(lex) -> None:
    """`{a + b}` re-tokenizes as an expression."""
    toks = lex("let s = `result: {a + b}`")
    assert any(t.type == TokenIdentifier.IDENTIFIER and t.value == "a" for t in toks)
    assert any(t.type == TokenIdentifier.IDENTIFIER and t.value == "b" for t in toks)
    assert any(t.type == TokenOperator.PLUS for t in toks)


# ----- §11.1: pipe placeholder `_` -----


def test_bare_underscore_lexes_as_placeholder(lex: Callable[[str], list[Any]]) -> None:
    """Single-char `_` emits PLACEHOLDER with the lexeme as its value."""
    toks = lex("let _ = 1")
    placeholders = [t for t in toks if t.type == TokenIdentifier.PLACEHOLDER]
    assert len(placeholders) == 1
    assert placeholders[0].value == "_"
    assert not any(
        t.type == TokenIdentifier.IDENTIFIER and t.value == "_" for t in toks
    )


def test_bare_underscore_as_value_lexes_as_placeholder(lex: Callable[[str], list[Any]]) -> None:
    """`_` on the RHS of a declaration emits PLACEHOLDER."""
    toks = lex("let a = _")
    assert any(t.type == TokenIdentifier.PLACEHOLDER for t in toks)


def test_bare_underscore_in_call_args_lexes_as_placeholder(lex: Callable[[str], list[Any]]) -> None:
    """`_` inside a call argument list emits PLACEHOLDER."""
    toks = lex("print(_)")
    assert any(t.type == TokenIdentifier.PLACEHOLDER for t in toks)


def test_multiple_bare_underscores_each_emit_placeholder(lex: Callable[[str], list[Any]]) -> None:
    """Two bare `_` on one line produce two PLACEHOLDER tokens."""
    toks = lex("let _ = _")
    placeholders = [t for t in toks if t.type == TokenIdentifier.PLACEHOLDER]
    assert len(placeholders) == 2


@pytest.mark.parametrize("name", ["_foo", "a_b", "__init__", "Foo_", "_1", "__", "a_"])
def test_underscore_forms_stay_identifier(lex: Callable[[str], list[Any]], name: str) -> None:
    """Identifiers that merely contain `_` are not placeholders."""
    toks = lex(f"let {name} = 1")
    assert not any(t.type == TokenIdentifier.PLACEHOLDER for t in toks)
    assert any(
        t.type == TokenIdentifier.IDENTIFIER and t.value == name for t in toks
    )


def test_mixed_underscore_usage_in_function(lex: Callable[[str], list[Any]]) -> None:
    """Full function: bare `_` in param and body are PLACEHOLDER; `_foo`/`__` are IDENTIFIER."""
    source = (
        "fn sum_to(acc: int32, _: none) -> int32:\n"
        "    let _ = acc\n"
        "    let _ignored_name = acc\n"
        "    let __ = acc\n"
        "    return acc\n"
    )
    toks = lex(source)
    placeholders = [t for t in toks if t.type == TokenIdentifier.PLACEHOLDER]
    identifiers = {t.value for t in toks if t.type == TokenIdentifier.IDENTIFIER}

    assert len(placeholders) == 2  # param `_` + `let _`
    assert "_ignored_name" in identifiers
    assert "__" in identifiers
    placeholder_values = {t.value for t in placeholders}
    assert placeholder_values == {"_"}
    assert "_ignored_name" not in placeholder_values
    assert "__" not in placeholder_values


def test_pipe_followed_by_placeholder_lexes_adjacent_tokens(lex: Callable[[str], list[Any]]) -> None:
    """`10 |> _ + 2` lexes as INTEGER PIPE PLACEHOLDER PLUS INTEGER."""
    toks = lex("fn main() -> none:\n    let y = 10 |> _ + 2\n")
    types = [t.type for t in toks]
    pipe_idx = types.index(TokenOperator.PIPE)
    assert types[pipe_idx + 1] == TokenIdentifier.PLACEHOLDER
    assert types[pipe_idx + 2] == TokenOperator.PLUS


def test_chained_pipe_placeholder_sequence(lex: Callable[[str], list[Any]]) -> None:
    """`1 |> _ * 3 |> _ - 1` has two PIPE+PLACEHOLDER adjacencies."""
    toks = lex("fn main() -> none:\n    let z = 1 |> _ * 3 |> _ - 1\n")
    pipe_positions = [i for i, t in enumerate(toks) if t.type == TokenOperator.PIPE]
    assert len(pipe_positions) == 2
    for i in pipe_positions:
        assert toks[i + 1].type == TokenIdentifier.PLACEHOLDER
