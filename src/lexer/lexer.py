"""Lexer for the Sigil programming language.

Converts raw source lines into a flat token stream, generating layout tokens
(INDENT/DEDENT/NEWLINE/EOF) and collecting all errors before raising an
``ExceptionGroup``. Operator and keyword tables live in ``rules``; pure
numeric / string / template scanners live in ``scanners``. ``Lexer``
orchestrates them and aggregates errors; ``layout`` decides where blocks and
statements end.
"""

import re

from src.lexer.layout import BLOCK_EXPRESSIONS, LAYOUT_OPERATORS, Layout
from src.lexer.rules import (
    KEYWORD_CASEFOLD,
    KEYWORD_LEXEMES,
    KEYWORD_SPECIAL_MAP,
    OPERATORS_SORTED,
    OP_FIRST_CHARS,
    OP_MAP,
    TYPE_LEXEMES,
    TYPE_CASEFOLD,
)
from src.lexer.scanners import (
    match_byte_literal,
    match_char_literal,
    match_numeric_literal,
    match_raw_string_literal,
    match_special_literal,
    match_string_interpolation,
    match_string_interpolation_internals,
    match_string_literal,
)
from src.lexer.token import (
    Token,
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenKeyword,
    TokenKeywordSpecial,
    TokenLiteral,
    TokenOperator,
    TokenType,
)


# After these, a reserved word is the name of a method.
BEFORE_METHOD_NAME = frozenset({TokenDelimiter.DOT, TokenOperator.SAFE_DOT, TokenKeyword.FN})


class Lexer:
    """Tokenizes Sigil source lines into a list of ``Token`` objects.

    Tracks indentation to emit INDENT/DEDENT pairs. Collects all lexing errors
    and raises ``ExceptionGroup`` at the end if any were found.
    """

    def __init__(self, filename: str, lines: list[str]):
        self._lines = lines
        self._filename = filename
        self._line_number = 0
        self._tokens: list[Token] = []
        self._layout = Layout(filename, self._tokens)
        self._indentation = 0  # Leading spaces of the current line
        self._errors: list[Exception] = []
        # Operator and keyword lookup tables are module-level constants
        # (OPERATORS_SORTED, OP_FIRST_CHARS, KEYWORD_SPECIAL_MAP,
        # KEYWORD_LEXEMES, TYPE_LEXEMES), referenced directly; no per-instance
        # rebuild.

    def _add_token(self, token_type: TokenType, value: str, index: int, end: int | None = None):
        """Append a token at a zero-based index; ``end`` is the exclusive end when ``value`` is not the source text."""
        self._tokens.append(
            Token(
                filename=self._filename,
                line=self._line_number,
                column=index + 1,
                type=token_type,
                value=value,
                end_column=(index + len(value) if end is None else end) + 1,
            )
        )

    def _record_error(self, message: str, index: int, error_type: type[SyntaxError] = SyntaxError) -> None:
        self._errors.append(error_type(message, (self._filename, self._line_number, index + 1, None)))

    def _record_scanner_error(self, error: SyntaxError, column_offset: int) -> None:
        self._record_error(error.msg, column_offset + (error.offset or 1) - 1)

    def _is_ident_start(self, ch: str) -> bool:
        """Returns True if ch can start an identifier (alpha, underscore, non-ASCII)."""
        return ch.isalpha() or ch == "_" or ord(ch) > 127

    def _is_ident_part(self, ch: str) -> bool:
        """Returns True if ch can continue an identifier (alnum, underscore, non-ASCII)."""
        return ch.isalnum() or ch == "_" or ord(ch) > 127

    def _is_operator_start(self, ch: str) -> bool:
        """Returns True if ch is the first character of any known operator."""
        return ch in OP_FIRST_CHARS

    def _match_regular_keyword(
        self, lexeme: str, index: int
    ) -> TokenKeyword | TokenKeywordSpecial | TokenIdentifier | TokenAnnotationTypes:
        """Classifies a lexeme as keyword, annotation, special keyword, or identifier.

        Keywords and annotations are lowercase-only: ``fn``, ``function``, ``int``
        are valid, but ``FN``, ``Function``, ``Int`` are lex errors (M26), not
        identifiers. Special keywords (e.g. ``λ``) are matched exactly.
        """
        if lexeme in KEYWORD_LEXEMES:
            return KEYWORD_LEXEMES[lexeme]
        if lexeme in TYPE_LEXEMES:
            return TYPE_LEXEMES[lexeme]
        if lexeme == "Union":
            return KEYWORD_LEXEMES["union"]
        # Bare `_` is the pipe placeholder (§11.1). `_foo` and `a_b` stay
        # IDENTIFIER — the only lexeme affected is the single-character one.
        if lexeme == "_":
            return TokenIdentifier.PLACEHOLDER
        # The class of std.regex, whose name is no wrong `match`
        if lexeme == "Match":
            return TokenIdentifier.IDENTIFIER
        lowered = lexeme.lower()
        if lowered in KEYWORD_CASEFOLD or lowered in TYPE_CASEFOLD:
            self._record_error(f"Invalid casing for reserved word '{lexeme}'", index)
            return TokenIdentifier.IDENTIFIER
        if lexeme in KEYWORD_SPECIAL_MAP:
            return KEYWORD_SPECIAL_MAP[lexeme]
        return TokenIdentifier.IDENTIFIER

    def _match_operator(self, line: str, i: int):
        """Finds the longest matching operator at the current position."""
        if not self._is_operator_start(line[i]):
            return None
        for op in OPERATORS_SORTED:
            if line.startswith(op, i):
                if op == "?." and line[i + 2 : i + 3].isdigit():
                    continue  # ``c ?.5 : 1.5`` is a ternary with a float branch.
                return op, i + len(op)
        return None

    def _match_byte_literal(self, i: int, line: str):
        """Thin wrapper to keep the call-site compact and reject misuse."""
        return match_byte_literal(i, line)

    def _match_char_literal(self, i: int, line: str):
        """Thin wrapper to keep the call-site compact and reject misuse."""
        return match_char_literal(i, line)

    def _match_string_literal(self, i: int, line: str):
        """Thin wrapper to keep the call-site compact and reject misuse."""
        return match_string_literal(i, line)

    def _match_string_interpolation(self, i: int, line: str):
        """Thin wrapper to keep the call-site compact and reject misuse."""
        return match_string_interpolation(i, line)

    def _match_string_interpolation_internals(self, lexeme: str):
        """Thin wrapper to keep the call-site compact and reject misuse."""
        return match_string_interpolation_internals(lexeme)

    def _match_special_literal(self, lexeme: str):
        """Thin wrapper to keep the call-site compact."""
        return match_special_literal(lexeme)

    def _tokenize_line(self, line: str, column_offset: int) -> None:
        """Tokenize a source line or a slice of it inside a template."""
        i, L = 0, len(line)
        while i < L:
            ch = line[i]

            # comment start (only when not inside a string)
            if ch == "#":
                break

            # skip inline whitespace
            if ch.isspace():
                i += 1
                continue

            # Dot runs and ranges: classify 1/2/3 dots explicitly and
            # reject 4+. Must come before the numeric branch so `.5` is still
            # routed there (guard: skip this pass when the next char is a digit).
            if ch == "." and not (i + 1 < L and line[i + 1].isdigit()):
                start = i
                while i < L and line[i] == ".":
                    i += 1
                run = i - start
                if run == 1:
                    # DOT requires a following identifier (member access).
                    j = i
                    while j < L and line[j].isspace():
                        j += 1
                    # Inside brackets the name may be on the next line; the parser checks that it is there.
                    ends_line = j >= L or line[j] == "#"
                    named = self._layout.in_brackets if ends_line else line[j].isalpha() or line[j] == "_"
                    if not named:
                        self._record_error("Expected member name after '.'", column_offset + start)
                        i = L
                        continue
                    self._add_token(TokenDelimiter.DOT, ".", column_offset + start)
                elif run == 2:
                    # `..=` → RANGE_INCLUSIVE; `..<` is permanently rejected;
                    # otherwise `..` → RANGE.
                    if i < L and line[i] == "=":
                        i += 1
                        self._add_token(TokenOperator.RANGE_INCLUSIVE, "..=", column_offset + start)
                    elif i < L and line[i] == "<":
                        self._record_error("'..<' is not supported; use '..' or '..='", column_offset + start)
                        i = L
                        continue
                    else:
                        self._add_token(TokenOperator.RANGE, "..", column_offset + start)
                elif run == 3:
                    self._add_token(TokenLiteral.ELLIPSIS, "...", column_offset + start)
                else:
                    self._record_error(f"Invalid dot sequence '{'.' * run}'", column_offset + start)
                    i = L
                    continue
                continue

            # String Interpolation. The matcher always returns or raises when called
            # on a backtick; no None branch.
            if ch == "`":
                try:
                    lexeme, new_i = self._match_string_interpolation(i, line)
                except SyntaxError as exc:
                    self._record_scanner_error(exc, column_offset)
                    i = L
                    continue
                body_start = column_offset + i + 1
                around = self._layout.isolate()
                self._add_token(TokenDelimiter.BACKSTICK, "`", column_offset + i)
                self._add_token(TokenLiteral.STRING_TEMPLATE, lexeme, body_start)
                segments = self._match_string_interpolation_internals(lexeme)
                if segments:
                    for body, segment_start, is_raw_string in segments:
                        if is_raw_string:
                            self._add_token(TokenLiteral.STRING, body, body_start + segment_start)
                        else:
                            self._tokenize_line(body, body_start + segment_start)
                else:
                    self._add_token(TokenLiteral.STRING, lexeme, body_start)
                self._layout.restore(around)
                self._add_token(TokenDelimiter.BACKSTICK, "`", column_offset + new_i - 1)
                i = new_i
                continue

            # String Literals, also raw ones: r'...' and r"...". The matchers return a
            # tuple or raise; on raise we record the error and skip the rest of the line
            # so the caller does not fall through to the unknown-character branch.
            is_raw = ch == "r" and line[i + 1 : i + 2] in {"'", '"'}
            if ch == "'" or is_raw:
                try:
                    lexeme, new_i = (match_raw_string_literal if is_raw else self._match_string_literal)(i, line)
                except SyntaxError as exc:
                    self._record_scanner_error(exc, column_offset)
                    i = L
                    continue
                self._add_token(TokenLiteral.STRING, lexeme, column_offset + i, column_offset + new_i)
                i = new_i
                continue

            # Byte literals: b'<bytes>'. Guard against falling through to the
            # identifier branch (which would emit IDENTIFIER('b') then the
            # STRING body). Bare `b` falls through to the identifier branch
            # below, so `let b = 1` keeps parsing.
            if ch == "b" and i + 1 < L and line[i + 1] == "'":
                try:
                    lexeme, new_i = self._match_byte_literal(i, line)
                except SyntaxError as exc:
                    self._record_scanner_error(exc, column_offset)
                    i = L
                    continue
                self._add_token(TokenLiteral.BYTE, lexeme, column_offset + i, column_offset + new_i)
                i = new_i
                continue

            if ch == "c" and i + 1 < L and line[i + 1] == "'":
                try:
                    lexeme, new_i = self._match_char_literal(i, line)
                except SyntaxError as exc:
                    self._record_scanner_error(exc, column_offset)
                    i = L
                    continue
                self._add_token(TokenLiteral.CHAR, lexeme, column_offset + i, column_offset + new_i)
                i = new_i
                continue

            # Numeric Literals
            if ch.isdigit() or (ch == "." and i + 1 < L and line[i + 1].isdigit()):
                try:
                    num_result = match_numeric_literal(i, line)
                except SyntaxError as exc:
                    self._record_scanner_error(exc, column_offset)
                    i = L  # skip rest of malformed line; tokenize() raises ExceptionGroup
                    continue
                if num_result:
                    token_type, lexeme, new_i = num_result
                    self._add_token(token_type, lexeme, column_offset + i, column_offset + new_i)
                    i = new_i
                    continue

            # Identifiers, Keywords, and Literals
            if self._is_ident_part(ch):
                # Math aliases (`∈`, `∧`, `∨`, `¬`, `∃`, `∀`, `λ`) are
                # keyword tokens, not identifier heads. Emit them as their
                # own token and resume scanning at the next character.
                if ch in KEYWORD_SPECIAL_MAP:
                    self._add_token(KEYWORD_SPECIAL_MAP[ch], ch, column_offset + i)
                    i += 1
                    continue
                start = i
                while i < L and self._is_ident_part(line[i]):
                    i += 1
                lexeme = line[start:i]

                index = column_offset + start

                special_literal = self._match_special_literal(lexeme)
                if special_literal is not None:
                    self._add_token(special_literal, lexeme, index)
                    continue

                if lexeme and lexeme[0].isdigit():
                    self._record_error(f"Invalid identifier starting with a digit: '{lexeme}'", index)
                keyword_type = self._match_regular_keyword(lexeme, index)
                names_method = self._tokens and self._tokens[-1].type in BEFORE_METHOD_NAME
                self._add_token(keyword_type, lexeme, index)
                if keyword_type in BLOCK_EXPRESSIONS and not names_method:
                    self._layout.block_expression(self._indentation)
                continue

            # Operators and Delimiters
            op_result = self._match_operator(line, i)
            if op_result:
                lexeme, new_i = op_result
                kind = OP_MAP[lexeme]
                if kind in LAYOUT_OPERATORS:
                    self._layout.before_operator(kind, self._line_number, column_offset + i)
                self._add_token(kind, lexeme, column_offset + i)
                i = new_i
                continue

            # If we reach here, it's an unknown character
            self._record_error(f"Unknown character: '{ch}'", column_offset + i)
            i += 1

    def tokenize(self) -> list[Token]:
        """Tokenizes all input lines into a flat list of tokens.

        Emits INDENT/DEDENT pairs for blocks, NEWLINE after each line outside
        brackets, and a final EOF. Raises ``ExceptionGroup`` if any
        lexing errors were collected.

        Returns:
            The complete token stream.
        """
        for line_number, raw_line in enumerate(self._lines, 1):
            self._line_number = line_number
            line = raw_line

            # Tabs are not allowed anywhere on the line
            if (tab := line.find("\t")) != -1:
                self._record_error("Tabs are not allowed.", tab, IndentationError)

            # Find first non-space character
            i = 0
            while i < len(line) and line[i] == " ":
                i += 1

            # Skip blank lines and comment-only lines
            if i >= len(line) or (i < len(line) and line[i] == "#"):
                self._layout.end_line(line_number, len(line))
                continue

            leading_spaces = self._indentation = i
            word = re.match(r"\w+", line[i:]) if self._layout.in_brackets else None
            first = KEYWORD_LEXEMES.get(word.group()) if word else line[i]
            if not self._layout.start_line(line_number, leading_spaces, first):
                self._record_error(
                    "Unindent does not match any outer indentation level.", leading_spaces, IndentationError
                )

            # Tokenize the actual line content (without leading indentation)
            content = line[leading_spaces:]
            self._tokenize_line(content, column_offset=leading_spaces)
            self._layout.end_line(line_number, len(line))

        self._layout.end_file(self._line_number)

        if self._errors:
            raise ExceptionGroup("Lexing errors occurred", self._errors)

        return self._tokens
