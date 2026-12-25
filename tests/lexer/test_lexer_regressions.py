from collections.abc import Callable
from typing import Any

import pytest

from conftest import token_types
from src.lexer import (
    Lexer,
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenLiteral,
    TokenOperator,
)
from src.lexer.scanners import decode_string_value


def test_token_columns_point_to_source_characters() -> None:
    line = "    let text = `prefix { value + 1 } suffix`"
    tokens = Lexer(filename="template.sl", lines=[line]).tokenize()

    assert [(token.value, token.column) for token in tokens[1:-1]] == [
        ("let", 5),
        ("text", 9),
        ("=", 14),
        ("`", 16),
        ("prefix { value + 1 } suffix", 17),
        ("prefix ", 17),
        ("value", 26),
        ("+", 32),
        ("1", 34),
        (" suffix", 37),
        ("`", 44),
        ("\n", 45),
        ("", 1),
    ]


def test_token_end_columns_cover_the_source_text() -> None:
    line = "let s = 'ab' + b'c' + c'd' + 10_000 + `x{ y }`"
    tokens = Lexer(filename="span.sl", lines=[line]).tokenize()

    spans = [(token.value, token.column, token.end_column) for token in tokens[:-2]]

    for value, column, end_column in spans:
        assert end_column is not None and end_column > column or value == ""
    assert [line[column - 1 : end_column - 1] for _, column, end_column in spans] == [
        "let",
        "s",
        "=",
        "'ab'",
        "+",
        "b'c'",
        "+",
        "c'd'",
        "+",
        "10_000",
        "+",
        "`",
        "x{ y }",
        "x",
        "y",
        "`",
    ]


# ----- Operator matching -----


def test_string_decoder_rejects_python_only_escapes() -> None:
    with pytest.raises(ValueError, match="unsupported escape"):
        decode_string_value(r"\x41")


def test_string_decoder_accepts_sigil_escapes() -> None:
    assert decode_string_value(r"A\u{1F642}\0") == "A🙂\0"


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
    types = token_types(lex("fn main() -> None:\n    if true:\n        let x = 1\n"))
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


@pytest.mark.parametrize("bad", ["1000_", "1_0_"])
def test_invalid_underscore_integer_rejected(bad: str, lex: Callable[[str], list[Any]]) -> None:
    from src.lexer.lexer import Lexer

    lexer = Lexer(filename="bad.sl", lines=[f"let x = {bad}"])
    with pytest.raises(ExceptionGroup) as excinfo:
        lexer.tokenize()
    assert any("Invalid" in str(e) for e in excinfo.value.exceptions)


@pytest.mark.parametrize(
    "bad",
    ["0x_FF", "0b_10", "0o7_", "1_.2", "1._2", "1e_2", "1e+_2", "1_e2", "1.0e1_"],
)
def test_numeric_separators_must_be_between_digits(bad: str) -> None:
    from src.lexer.lexer import Lexer

    with pytest.raises(ExceptionGroup) as excinfo:
        Lexer(filename="bad.sl", lines=[f"let x = {bad}"]).tokenize()
    assert any("Invalid numeric literal" in str(e) for e in excinfo.value.exceptions)


@pytest.mark.parametrize("number", ["0xFF_FF", "0o7_77", "0b1010_0101", "1_000.2_5e1_0", "1_000i"])
def test_numeric_separators_are_preserved_between_digits(number: str) -> None:
    from src.lexer.lexer import Lexer

    tokens = Lexer(filename="valid.sl", lines=[f"let x = {number}"]).tokenize()
    literal = next(
        token for token in tokens if token.type in {TokenLiteral.INTEGER, TokenLiteral.FLOAT, TokenLiteral.COMPLEX}
    )
    assert literal.value == number


@pytest.mark.parametrize("float_value", ["1.0", "0.5", ".5", "1e3", "1e-3", "1.0e+3"])
def test_float_forms_currently_supported(float_value: str, lex: Callable[[str], list[Any]]) -> None:
    types = token_types(lex(f"let x = {float_value}"))
    assert TokenLiteral.FLOAT in types


@pytest.mark.parametrize("complex_value", ["1+2i", "1-2i", "3i"])
def test_complex_literal_form(complex_value: str, lex: Callable[[str], list[Any]]) -> None:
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


@pytest.mark.parametrize("bad", ["1e+", "1.5e+", ".5e+", "1.e+"])
def test_empty_float_exponent_rejected(bad: str) -> None:
    from src.lexer.lexer import Lexer

    with pytest.raises(ExceptionGroup) as excinfo:
        Lexer(filename="bad.sl", lines=[f"let x = {bad}"]).tokenize()
    assert any("Invalid numeric literal" in str(e) for e in excinfo.value.exceptions)


@pytest.mark.parametrize(
    "bad",
    ["1e+", "1.5e+", "2_", "0o9", "0b102", "0xZZ"],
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


def test_nested_interpolation_rejected() -> None:
    """Nested braces inside an interpolation body are rejected."""
    from src.lexer.lexer import Lexer

    src = "let s = `a {b {c}} d`"
    lexer = Lexer(filename="nested.sl", lines=[src])
    with pytest.raises(ExceptionGroup) as excinfo:
        lexer.tokenize()
    assert any("Nested braces" in str(e) for e in excinfo.value.exceptions)


def test_backtick_inside_interpolation_rejected() -> None:
    """A backtick inside `{ ... }` is invalid (would close the outer template)."""
    from src.lexer.lexer import Lexer

    src = "let s = `outer { `inner {a}` }`"
    lexer = Lexer(filename="bt.sl", lines=[src])
    with pytest.raises(ExceptionGroup) as excinfo:
        lexer.tokenize()
    assert any("Backtick not allowed" in str(e) for e in excinfo.value.exceptions)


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


def test_unterminated_string_at_start_of_line() -> None:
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
    assert not any(t.type == TokenIdentifier.IDENTIFIER and t.value == "name" for t in toks)


def test_escaped_outer_braces_around_interpolation(lex) -> None:
    """`\\{{name}\\}` is: raw `{`, interpolate `name`, raw `}`."""
    toks = lex(r"let s = `\{{name}\}`")
    strings = [t.value for t in toks if t.type == TokenLiteral.STRING]
    assert strings == ["{", "}"]
    assert any(t.value == "name" for t in toks if t.type == TokenIdentifier.IDENTIFIER)


def test_interpolation_body_is_expression(lex) -> None:
    """`{a + b}` re-tokenizes as an expression."""
    toks = lex("let s = `result: {a + b}`")
    assert any(t.type == TokenIdentifier.IDENTIFIER and t.value == "a" for t in toks)
    assert any(t.type == TokenIdentifier.IDENTIFIER and t.value == "b" for t in toks)
    assert any(t.type == TokenOperator.PLUS for t in toks)


# ----- Pipe placeholder `_` -----


def test_bare_underscore_lexes_as_placeholder(lex: Callable[[str], list[Any]]) -> None:
    """Single-char `_` emits PLACEHOLDER with the lexeme as its value."""
    toks = lex("let _ = 1")
    placeholders = [t for t in toks if t.type == TokenIdentifier.PLACEHOLDER]
    assert len(placeholders) == 1
    assert placeholders[0].value == "_"
    assert not any(t.type == TokenIdentifier.IDENTIFIER and t.value == "_" for t in toks)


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
    assert any(t.type == TokenIdentifier.IDENTIFIER and t.value == name for t in toks)


def test_mixed_underscore_usage_in_function(lex: Callable[[str], list[Any]]) -> None:
    """Full function: bare `_` in param and body are PLACEHOLDER; `_foo`/`__` are IDENTIFIER."""
    source = (
        "fn sum_to(acc: int32, _: None) -> int32:\n"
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
    toks = lex("fn main() -> None:\n    let y = 10 |> _ + 2\n")
    types = [t.type for t in toks]
    pipe_idx = types.index(TokenOperator.PIPE)
    assert types[pipe_idx + 1] == TokenIdentifier.PLACEHOLDER
    assert types[pipe_idx + 2] == TokenOperator.PLUS


def test_chained_pipe_placeholder_sequence(lex: Callable[[str], list[Any]]) -> None:
    """`1 |> _ * 3 |> _ - 1` has two PIPE+PLACEHOLDER adjacencies."""
    toks = lex("fn main() -> None:\n    let z = 1 |> _ * 3 |> _ - 1\n")
    pipe_positions = [i for i, t in enumerate(toks) if t.type == TokenOperator.PIPE]
    assert len(pipe_positions) == 2
    for i in pipe_positions:
        assert toks[i + 1].type == TokenIdentifier.PLACEHOLDER


# ----- Byte literal -----


def test_byte_literal_emitted(lex: Callable[[str], list[Any]]) -> None:
    """`b'\\x0a'` tokenizes as a single TokenLiteral.BYTE, not
    IDENTIFIER('b') + STRING."""
    toks = lex("let x = b'\\x0a'")
    type_set = {t.type for t in toks}
    assert TokenLiteral.BYTE in type_set
    # No spurious IDENTIFIER('b') token.
    byte_tok = next(t for t in toks if t.type == TokenLiteral.BYTE)
    assert byte_tok.value == "\\x0a"


def test_char_literal_emitted(lex: Callable[[str], list[Any]]) -> None:
    toks = lex("c'x'")
    char_tok = next(t for t in toks if t.type == TokenLiteral.CHAR)
    assert char_tok.value == "x"


@pytest.mark.parametrize("value", ["\ud800", "\\ud800", "\\U0000D800"])
def test_char_literal_rejects_surrogate_scalars(value: str) -> None:
    from src.lexer.scanners import decode_char_literal

    with pytest.raises(ValueError):
        decode_char_literal(value)


@pytest.mark.parametrize("value", ["raw\ud800surrogate", r"\u{D800}"])
def test_string_literal_rejects_surrogate_scalars(value: str) -> None:
    with pytest.raises(ValueError):
        decode_string_value(value)


@pytest.mark.parametrize(
    "source, expected_value",
    [
        ("b''", ""),
        ("b'abc'", "abc"),
        ("b'\\x0a'", "\\x0a"),
        ("b'\\n'", "\\n"),
        ("b'\\\\'", "\\\\"),
    ],
)
def test_byte_literal_value(lex, source, expected_value) -> None:
    """`b'...'` tokenizes as one TokenLiteral.BYTE; the value is the
    unescaped byte string the parser/codegen pass through."""
    toks = lex(source)
    byte_tok = next(t for t in toks if t.type == TokenLiteral.BYTE)
    assert byte_tok.value == expected_value


def test_b_alone_is_identifier_not_byte(lex: Callable[[str], list[Any]]) -> None:
    """A bare `b` (no quote) stays IDENTIFIER so `let b = 1` keeps parsing."""
    toks = lex("let b = 1")
    b_idents = [t for t in toks if t.type == TokenIdentifier.IDENTIFIER and t.value == "b"]
    assert len(b_idents) == 1
    assert TokenLiteral.BYTE not in {t.type for t in toks}


def test_unterminated_byte_literal_reports_one_error() -> None:
    """`b'...` (no closing quote) records exactly one SyntaxError."""
    from src.lexer import Lexer

    lexer = Lexer(filename="bad.sl", lines=["let x = b'\\x0a"])
    with pytest.raises(ExceptionGroup) as excinfo:
        lexer.tokenize()
    assert len(excinfo.value.exceptions) == 1
    assert "Unterminated byte literal" in str(excinfo.value.exceptions[0])


# ----- Four consecutive dots -----


def test_four_dots_rejected(lex: Callable[[str], list[Any]]) -> None:
    """Four dots must NOT emit the ELLIPSIS token; it should be a lex
    error (dot discipline)."""
    with pytest.raises(ExceptionGroup):
        lex("let x = ....")


# ----- Dot discipline -----


def test_dot_before_identifier_emits_dot(lex: Callable[[str], list[Any]]) -> None:
    """`a.b` is the canonical member access and stays unchanged."""
    types = token_types(lex("let x = a.b"))
    assert TokenDelimiter.DOT in types


def test_trailing_dot_errors(lex: Callable[[str], list[Any]]) -> None:
    """A trailing dot must require a member name after it (`a.` is invalid)."""
    from src.lexer import Lexer

    lexer = Lexer(filename="t.sl", lines=["let x = a."])
    with pytest.raises(ExceptionGroup) as excinfo:
        lexer.tokenize()
    assert any("Expected member name" in str(e) for e in excinfo.value.exceptions)


@pytest.mark.parametrize(
    "tail",
    ["+", ")", ",", "\n"],
)
def test_dot_before_non_identifier_errors(tail: str, lex: Callable[[str], list[Any]]) -> None:
    """`.` followed by anything that isn't an identifier-start or placeholder
    raises. Trailing whitespace doesn't count (the member name must come
    after the dot, modulo spaces)."""
    from src.lexer import Lexer

    source = f"let x = a.{tail}"
    lexer = Lexer(filename="t.sl", lines=[source])
    with pytest.raises(ExceptionGroup) as excinfo:
        lexer.tokenize()
    assert any("Expected member name" in str(e) for e in excinfo.value.exceptions)


def test_dot_before_string_errors(lex: Callable[[str], list[Any]]) -> None:
    with pytest.raises(ExceptionGroup):
        lex("x.'field'")


def test_leading_dot_float_unchanged(lex: Callable[[str], list[Any]]) -> None:
    """The dot-run pre-pass must not steal `.5` from the numeric branch."""
    types = token_types(lex("let x = .5"))
    assert TokenLiteral.FLOAT in types


def test_three_dots_still_ellipsis(lex: Callable[[str], list[Any]]) -> None:
    """Three dots keep producing ELLIPSIS."""
    from collections import Counter

    types = token_types(lex("let x = ..."))
    counts = Counter(types)
    assert counts[TokenLiteral.ELLIPSIS] == 1
    assert counts.get(TokenDelimiter.DOT, 0) == 0


def test_double_dot_emits_range(lex: Callable[[str], list[Any]]) -> None:
    """Two dots emit `RANGE` (range literal syntax)."""
    types = token_types(lex("let r = 0..10"))
    assert TokenOperator.RANGE in types


# ----- Range tokens -----


@pytest.mark.parametrize(
    "source, expected_token",
    [
        ("let r = 0..10", TokenOperator.RANGE),
        ("let r = 0..=10", TokenOperator.RANGE_INCLUSIVE),
        ("0..n", TokenOperator.RANGE),
        ("0..=n", TokenOperator.RANGE_INCLUSIVE),
    ],
)
def test_range_tokens(lex: Callable[[str], list[Any]], source: str, expected_token: Any) -> None:
    """`..` emits `RANGE`; `..=` emits `RANGE_INCLUSIVE`; `..<` is rejected."""
    types = token_types(lex(source))
    assert expected_token in types


def test_half_open_range_rejected(lex: Callable[[str], list[Any]]) -> None:
    """`..<` is permanently rejected (no half-open token). Use `..` or `..=`."""
    from src.lexer import Lexer

    lexer = Lexer(filename="t.sl", lines=["let r = 0..<10"])
    with pytest.raises(ExceptionGroup) as excinfo:
        lexer.tokenize()
    assert any("'..<'" in str(e) and "not supported" in str(e) for e in excinfo.value.exceptions)


def test_range_numeric_branch_does_not_swallow_dots(lex: Callable[[str], list[Any]]) -> None:
    """The numeric branch stops before `..` so a range literal isn't parsed as FLOAT `0.0`."""
    types = token_types(lex("let r = 0..10"))
    assert TokenLiteral.INTEGER in types
    assert TokenOperator.RANGE in types
    # No FLOAT token from the leading zero.
    float_count = sum(1 for t in types if t == TokenLiteral.FLOAT)
    assert float_count == 0


# ----- Reserved keywords -----


FUTURE_RESERVED_KEYWORDS = [
    "try",
    "catch",
    "finally",
    "throw",
    "raise",
    "async",
    "await",
    "yield",
    "handle",
    "perform",
    "resume",
    "defer",
    "errdefer",
    "macro",
    "comptime",
    "abstract",
    "record",
    "protocol",
    "effect",
    "region",
    "alloc",
    "to_heap",
    "to_region",
    "linear",
    "affine",
    "until",
    "abort",
    "type",
    "literal",
    "live",
    "reloadable",
    "migrate",
    "var",
    "quote",
    "case",
    "any",
    "all",
    "unit",
]


@pytest.mark.parametrize("keyword", FUTURE_RESERVED_KEYWORDS)
def test_future_reserved_keyword_is_emitted(lex: Callable[[str], list[Any]], keyword: str) -> None:
    """Future syntax is reserved lexically before its parser is implemented."""
    toks = lex(f"let x = {keyword}")
    assert any(t.value == keyword and isinstance(t.type, TokenKeyword) for t in toks)


def test_self_type_is_reserved_with_distinct_casing(lex: Callable[[str], list[Any]]) -> None:
    toks = lex("let x: Self")
    assert any(t.type == TokenKeyword.SELF_TYPE and t.value == "Self" for t in toks)


def test_union_type_rejects_all_uppercase_casing() -> None:
    lexer = Lexer(filename="union.sl", lines=["let value: UNION[int32, string] = 1"])

    with pytest.raises(ExceptionGroup) as excinfo:
        lexer.tokenize()

    assert any("Invalid casing for reserved word" in str(error) for error in excinfo.value.exceptions)


@pytest.mark.parametrize("name", ["self_type", "recorded", "types", "variance", "cased", "migrated", "quotable"])
def test_keyword_lookalikes_remain_identifiers(lex: Callable[[str], list[Any]], name: str) -> None:
    toks = lex(f"let {name} = 1")
    assert any(t.type == TokenIdentifier.IDENTIFIER and t.value == name for t in toks)


@pytest.mark.parametrize("keyword", [*FUTURE_RESERVED_KEYWORDS, "Self"])
def test_future_reserved_keyword_wrong_case_rejected(keyword: str) -> None:
    """Reserved words reject casing changes instead of becoming identifiers."""
    wrong_case = "SELF" if keyword == "Self" else keyword.upper()
    lexer = Lexer(filename="t.sl", lines=[f"let x = {wrong_case}"])
    with pytest.raises(ExceptionGroup) as excinfo:
        lexer.tokenize()
    assert any("Invalid casing for reserved word" in str(e) for e in excinfo.value.exceptions)


# ----- Existing blocked keyword regressions -----


@pytest.mark.parametrize("keyword", ["raise", "comptime"])
def test_reserved_keyword_lowercase_emitted(lex: Callable[[str], list[Any]], keyword: str) -> None:
    """`raise` and `comptime` are recognized as keywords at lex time."""
    toks = lex(f"let x = {keyword}")
    types = [t.type for t in toks]
    assert TokenKeyword.RAISE in types or TokenKeyword.COMPTIME in types


@pytest.mark.parametrize("keyword", ["raise", "comptime"])
def test_reserved_keyword_in_expression_position(lex: Callable[[str], list[Any]], keyword: str) -> None:
    """`raise expr` or `comptime expr` is emitted as a keyword token."""
    toks = lex(f"let y = {keyword} x")
    types = [t.type for t in toks]
    assert TokenKeyword.RAISE in types or TokenKeyword.COMPTIME in types


@pytest.mark.parametrize("keyword", ["Raise", "RAISE", "Comptime", "COMPTIME"])
def test_reserved_keyword_wrong_case_rejected(keyword: str) -> None:
    """Wrong-case reserved words are rejected by the casing rule."""
    lexer = Lexer(filename="t.sl", lines=[f"let x = {keyword}"])
    with pytest.raises(ExceptionGroup) as excinfo:
        lexer.tokenize()
    assert any("Invalid casing for reserved word" in str(e) for e in excinfo.value.exceptions)


def test_reserved_keyword_cannot_be_identifier() -> None:
    """`let raise = 1` and `let comptime = 1` tokenize with a keyword
    token (not IDENTIFIER) — the parser cannot bind them as names.

    The lexer is correct to emit `RAISE`/`COMPTIME` as keyword tokens;
    the parser then rejects them in identifier position. We assert the
    token classification here and let the parser test cover the rejection.
    """
    for keyword, token_type in (
        ("raise", TokenKeyword.RAISE),
        ("comptime", TokenKeyword.COMPTIME),
    ):
        toks = Lexer(filename="t.sl", lines=[f"let {keyword} = 1"]).tokenize()
        types = [t.type for t in toks]
        assert token_type in types, f"expected {token_type} in {types}"
        # No IDENTIFIER token for the reserved name; the keyword takes its slot.
        ident_for_reserved = [t for t in toks if t.type == TokenIdentifier.IDENTIFIER and t.value == keyword]
        assert ident_for_reserved == []


def test_delete_is_a_name() -> None:
    """It names a method of HTTP, as in docs/examples/04-expert/21k-http.sl, and the language has no use for it."""
    assert Lexer("a.sl", ["delete"]).tokenize()[0].type == TokenIdentifier.IDENTIFIER
