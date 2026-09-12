"""Lexer for the Sigil programming language.

Converts raw source lines into a flat token stream, generating layout tokens
(INDENT/DEDENT/NEWLINE/EOF) and collecting all errors before raising an
``ExceptionGroup``.
"""

from src.lexer.token import (
    Token,
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenKeywordSpecial,
    TokenLiteral,
    TokenOperator,
    TokenType,
)

# Map lexemes to TokenOperator/TokenDelimiter (include longest first-safe set)
OP_MAP: dict[str, TokenOperator | TokenDelimiter | TokenLiteral] = {
    "//=": TokenOperator.FLOOR_DIV_EQUAL,
    "**=": TokenOperator.POWER_EQUAL,
    "<<=": TokenOperator.SHIFT_LEFT_EQUAL,
    ">>=": TokenOperator.SHIFT_RIGHT_EQUAL,
    "..=": TokenOperator.RANGE_INCLUSIVE,
    "..": TokenOperator.RANGE,
    "++": TokenOperator.INCREMENT,
    "--": TokenOperator.DECREMENT,
    "**": TokenOperator.POWER,
    "//": TokenOperator.FLOOR_DIV,
    "+=": TokenOperator.PLUS_EQUAL,
    "-=": TokenOperator.MINUS_EQUAL,
    "*=": TokenOperator.MULTIPLY_EQUAL,
    "/=": TokenOperator.DIV_EQUAL,
    "%=": TokenOperator.MOD_EQUAL,
    "&=": TokenOperator.AND_EQUAL,
    "|=": TokenOperator.OR_EQUAL,
    "^=": TokenOperator.XOR_EQUAL,
    "==": TokenOperator.EQUAL_EQUAL,
    "!=": TokenOperator.NOT_EQUAL,
    "<=": TokenOperator.LESS_EQUAL,
    ">=": TokenOperator.GREATER_EQUAL,
    "->": TokenOperator.ARROW,
    "=>": TokenOperator.DOUBLE_ARROW,
    "|>": TokenOperator.PIPE,
    "<<": TokenOperator.SHIFT_LEFT,
    ">>": TokenOperator.SHIFT_RIGHT,
    ":=": TokenOperator.WALRUS,
    "+": TokenOperator.PLUS,
    "-": TokenOperator.MINUS,
    "*": TokenOperator.MULTIPLY,
    "/": TokenOperator.DIVIDE,
    "%": TokenOperator.MOD,
    "=": TokenOperator.EQUAL,
    "<": TokenOperator.LESS,
    ">": TokenOperator.GREATER,
    "&": TokenOperator.AMPERSAND,
    "|": TokenOperator.BAR,
    "@": TokenOperator.AT,
    "^": TokenOperator.CARET,
    "!": TokenOperator.EXCLAMATION,
    "?": TokenOperator.QUESTION,
    "~": TokenOperator.TILDE,
    ",": TokenDelimiter.COMMA,
    ";": TokenDelimiter.SEMICOLON,
    ".": TokenDelimiter.DOT,
    ":": TokenDelimiter.COLON,
    "(": TokenDelimiter.LPAREN,
    ")": TokenDelimiter.RPAREN,
    "{": TokenDelimiter.LBRACE,
    "}": TokenDelimiter.RBRACE,
    "[": TokenDelimiter.LBRACKET,
    "]": TokenDelimiter.RBRACKET,
    "`": TokenDelimiter.BACKSTICK,
    "...": TokenLiteral.ELLIPSIS,
}


KEYWORD_LEXEMES: dict[str, TokenKeyword] = {
    kw.name.lower(): kw for kw in TokenKeyword.__members__.values() if kw != TokenKeyword.SELF_TYPE
}
KEYWORD_LEXEMES["fn"] = TokenKeyword.FN
KEYWORD_LEXEMES["function"] = TokenKeyword.FUNCTION
KEYWORD_LEXEMES["Self"] = TokenKeyword.SELF_TYPE

TYPE_LEXEMES: dict[str, TokenAnnotationTypes] = {
    annotation.name.lower(): annotation for annotation in TokenAnnotationTypes
}
TYPE_LEXEMES["int"] = TokenAnnotationTypes.INT32
TYPE_LEXEMES["float"] = TokenAnnotationTypes.FLOAT32

# Map special keywords (non-ASCII) to their existing keyword tokens.
KEYWORD_SPECIAL_MAP: dict[str, TokenKeyword | TokenKeywordSpecial] = {
    "λ": TokenKeywordSpecial.LAMBDA_SPECIAL,
    "Λ": TokenKeywordSpecial.LAMBDA_SPECIAL,
    "∈": TokenKeyword.IN,
    "∧": TokenKeyword.AND,
    "∨": TokenKeyword.OR,
    "¬": TokenKeyword.NOT,
    "∃": TokenKeyword.ANY,
    "∀": TokenKeyword.ALL,
}


# Derived lookup tables, built once at import and reused by every Lexer
# instance. Longest-match sort keeps the previous per-instance behavior.
OPERATORS_SORTED: list[str] = sorted(OP_MAP.keys(), key=len, reverse=True)
OP_FIRST_CHARS: frozenset[str] = frozenset(op[0] for op in OPERATORS_SORTED)
KEYWORDS_SPECIAL_SORTED: list[str] = sorted(KEYWORD_SPECIAL_MAP.keys(), key=len, reverse=True)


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
        self._indent_stack = [0]  # Stack to manage indentation levels
        self._errors: list[Exception] = []
        # Operator and keyword lookup tables are module-level constants
        # (OPERATORS_SORTED, OP_FIRST_CHARS, KEYWORDS_SPECIAL_SORTED,
        # KEYWORD_LEXEMES, TYPE_LEXEMES), referenced directly; no per-instance
        # rebuild.

    def _add_token(self, token_type: TokenType, value: str, column: int):
        """Helper to create and append a token."""
        self._tokens.append(
            Token(
                filename=self._filename,
                line=self._line_number,
                column=column,
                type=token_type,
                value=value,
            )
        )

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
        self, lexeme: str, column: int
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
        # Bare `_` is the pipe placeholder (§11.1). `_foo` and `a_b` stay
        # IDENTIFIER — the only lexeme affected is the single-character one.
        if lexeme == "_":
            return TokenIdentifier.PLACEHOLDER
        lowered = lexeme.lower()
        if lowered in KEYWORD_LEXEMES or lowered in TYPE_LEXEMES:
            self._errors.append(
                SyntaxError(
                    f"Invalid casing for reserved word '{lexeme}' at {self._filename}:{self._line_number}:{column + 1}"
                )
            )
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
                return op, i + len(op)
        return None

    def _match_special_literal(self, lexeme: str) -> TokenLiteral | None:
        """Returns BOOLEAN for ``true``/``false``, NONE for ``none``, else None."""
        if lexeme in {"true", "false"}:
            return TokenLiteral.BOOLEAN
        elif lexeme == "none":
            return TokenLiteral.NONE
        return None

    def _match_integer_literal(self, lexeme: str) -> TokenLiteral | None:
        """Returns INTEGER if lexeme is a valid integer, else None.

        Accepts decimal and prefixed forms (``0x``/``0o``/``0b``), with
        single underscores between digits. Rejects leading/trailing/double
        underscores.
        """
        if "__" in lexeme or lexeme.startswith("_") or lexeme.endswith("_"):
            return None
        number = lexeme.replace("_", "")
        if number.isdigit():
            return TokenLiteral.INTEGER
        if (
            len(number) > 2
            and number[0] == "0"
            and number[1] in "xX"
            and all(ch in "0123456789abcdefABCDEF" for ch in number[2:])
        ):
            return TokenLiteral.INTEGER
        if len(number) > 2 and number[0] == "0" and number[1] in "oO" and all(ch in "01234567" for ch in number[2:]):
            return TokenLiteral.INTEGER
        if len(number) > 2 and number[0] == "0" and number[1] in "bB" and all(ch in "01" for ch in number[2:]):
            return TokenLiteral.INTEGER
        return None

    @staticmethod
    def _valid_exponent(exponent: str) -> bool:
        """Returns True if exponent is non-empty digits with optional +/- sign."""
        return exponent != "" and exponent.lstrip("+-").isdigit()

    def _match_float_literal(self, lexeme: str) -> TokenLiteral | None:
        """Returns FLOAT if lexeme is a valid float, else None.

        Accepts forms with a decimal point (``1.0``, ``.5``) or an exponent
        (``1e3``, ``1.0e+3``), with single underscores between digits.
        """
        if "__" in lexeme or lexeme.startswith("_") or lexeme.endswith("_"):
            return None

        number = "".join(lexeme.split("_"))
        if "." in number:
            whole, dot, fraction = number.partition(".")
            if not dot or "." in fraction:
                return None

            if "e" in fraction.lower():
                mantissa, _, exponent = fraction.lower().partition("e")
                if not (whole.isdigit() or mantissa.isdigit()):
                    return None
                return TokenLiteral.FLOAT if self._valid_exponent(exponent) else None

            if whole.isdigit() or fraction.isdigit():
                return TokenLiteral.FLOAT
            return None

        if "e" in number.lower():
            base, _, exponent = number.lower().partition("e")
            if base.isdigit() and self._valid_exponent(exponent):
                return TokenLiteral.FLOAT
            return None

        return None

    def _match_complex_literal(self, lexeme: str) -> TokenLiteral | None:
        """Returns COMPLEX if lexeme ends in ``i`` with a valid numeric body, else None."""
        if lexeme.endswith("i"):
            number = lexeme[:-1]
            if self._match_integer_literal(number) is not None or self._match_float_literal(number) is not None:
                return TokenLiteral.COMPLEX
        return None

    def _match_numeric_literal(self, i: int, line: str) -> tuple[TokenLiteral, str, int] | None:
        """Scans a numeric literal starting at position ``i``, returns (type, lexeme, end).

        Handles prefixed integers (``0x``/``0o``/``0b``) and classifies the
        result in order: complex, float, integer. Raises ``SyntaxError`` if the
        scanned text is not a valid numeric literal.
        """
        start = i
        L = len(line)
        has_dot, has_e = False, False

        # Consume prefixed integers (0x/0o/0b) as a single candidate so that
        # `0x1F` classifies as one INTEGER and `0xZZ` errors as one token.
        if i + 1 < L and line[i] == "0" and line[i + 1] in "xXoObB":
            i += 2
            while i < L and (line[i].isalnum() or line[i] == "_"):
                i += 1
            lexeme = line[start:i]
            if (token_type := self._match_integer_literal(lexeme)) is not None:
                return (token_type, lexeme, i)
            raise SyntaxError(
                f"Invalid numeric literal: '{lexeme}' at {self._filename}:{self._line_number}:{start + 1}"
            )

        while i < L:
            ch = line[i]
            if ch.isdigit() or ch == "_":
                i += 1
            elif ch == "." and not has_dot and not has_e and not (i + 1 < L and line[i + 1] == "."):
                has_dot = True
                i += 1
            elif ch in "eE" and not has_e:
                has_e = True
                i += 1
                if i < L and line[i] in "+-":
                    i += 1
            elif ch == "i" and i > start:
                i += 1
                break
            elif ch.isalpha() or ch == "_":
                while i < L and self._is_ident_part(line[i]):
                    i += 1
                break
            else:
                break

        lexeme = line[start:i]
        if not lexeme or lexeme == ".":
            return None

        # The order of checks is important to avoid misclassification.
        # A complex number like '3i' could be seen as an integer '3'.
        # A float '3.0' could be seen as an integer '3'.
        # Order: Complex -> Float -> Integer
        if (token_type := self._match_complex_literal(lexeme)) is not None:
            return (token_type, lexeme, i)
        if (token_type := self._match_float_literal(lexeme)) is not None:
            return (token_type, lexeme, i)
        if (token_type := self._match_integer_literal(lexeme)) is not None:
            return (token_type, lexeme, i)

        raise SyntaxError(f"Invalid numeric literal: '{lexeme}' at {self._filename}:{self._line_number}:{start + 1}")

    def _match_byte_literal(
        self,
        i: int,
        line: str,
    ) -> tuple[str, int]:
        """Match a ``b'...'`` byte literal starting at ``line[i]`` (which must be ``b``).

        Returns ``(lexeme, new_i)`` on success or raises ``SyntaxError`` on an
        unterminated literal. The body follows the same escape rules as
        string literals; the lexer holds raw bytes, integer conversion is the
        analyzer/codegen's job.
        """
        if line[i] != "b" or i + 1 >= len(line) or line[i + 1] != "'":
            raise AssertionError("_match_byte_literal called with non-byte prefix")
        start = i + 2  # skip ``b'``
        j = start
        L = len(line)
        while j < L:
            ch = line[j]
            if ch == "\\" and j + 1 < L:
                j += 2  # keep the escaped pair in the value
                continue
            if ch == "'":
                return line[start:j], j + 1
            j += 1
        raise SyntaxError(f"Unterminated byte literal starting at column {i + 1}")

    def _match_string_literal(
        self,
        i: int,
        line: str,
    ) -> tuple[str, int]:
        """Match a single-quoted string literal starting at line[i].

        Returns ``(lexeme, new_i)`` on success or raises ``SyntaxError`` on an
        unterminated literal. Raising instead of appending to ``self._errors``
        keeps the caller from falling through to the unknown-character branch
        and emitting a second duplicate error.
        """
        if line[i] != "'":
            raise AssertionError("`_match_string_literal` called with non-quote")
        quote = line[i]
        start = i + 1
        j = start
        L = len(line)
        while j < L:
            ch = line[j]
            if ch == "\\" and j + 1 < L:
                j += 2  # keep the escaped pair in the value
                continue
            if ch == quote:
                return line[start:j], j + 1
            j += 1
        raise SyntaxError(f"Unterminated string literal starting at column {i + 1}")

    def _match_string_interpolation(self, i: int, line: str) -> tuple[str, int] | None:
        """Match a backtick template starting at line[i] (must be `` ` ``).

        Tracks `{` depth so:
        - nested `{` raises,
        - empty/whitespace-only body raises,
        - `\\{` / `\\}` inside a body raise,
        - a backtick inside `{ ... }` raises (no nested templates).

        The body returned is unchanged; escapes and segments are resolved by
        `_match_string_interpolation_internals`.
        """
        if line[i] != "`":
            raise AssertionError("`_match_string_interpolation` called with non-backtick")
        if i + 1 < len(line) and line[i + 1] == "`":
            return "", i + 2  # `` -> empty template

        body_start = i + 1
        j = i + 1
        L = len(line)
        depth = 0
        block_start = None
        block_has_content = False

        while j < L:
            ch = line[j]

            # Escape sequences are local two-char consumption; they do not
            # toggle any state. Inside an interpolation body they raise.
            if ch == "\\" and j + 1 < L and line[j + 1] in "{}":
                if depth > 0:
                    raise SyntaxError(f"Escape not allowed inside interpolation body at column {j}")
                j += 2
                continue

            if ch == "`":
                if depth == 1:
                    raise SyntaxError(f"Backtick not allowed inside interpolation body at column {j}")
                return line[body_start:j], j + 1

            if ch == "{":
                if depth == 1:
                    raise SyntaxError(f"Nested braces in interpolation at column {j}")
                depth = 1
                block_start = j + 1
                block_has_content = False
                j += 1
                continue

            if ch == "}" and depth == 1:
                if not block_has_content:
                    raise SyntaxError(f"Empty interpolation body at column {block_start - 1}")
                depth = 0
                block_start = None
                j += 1
                continue

            if depth == 1 and block_start is not None and not ch.isspace():
                block_has_content = True

            j += 1

        raise SyntaxError(f"Unterminated string interpolation starting at column {i}")

    def _match_string_interpolation_internals(self, lexeme: str) -> list[tuple[str, int, bool]]:
        """Split a template body into ordered `(text, column, is_raw_string)` segments.

        Outside `{ ... }` blocks, `\\{` emits literal `{` and `\\}` emits literal
        `}` into the surrounding STRING. Inside `{ ... }` blocks, escapes are
        invalid (rejected by the outer matcher before reaching here). The
        interpolation body itself is returned as `is_raw_string=False` for the
        caller to tokenize recursively.
        """
        segments: list[tuple[str, int, bool]] = []
        i, L = 0, len(lexeme)
        depth = 0
        block_start = 0
        raw_buf: list[str] = []
        raw_origin = 0

        def flush_raw(end: int) -> None:
            nonlocal raw_buf, raw_origin
            if raw_buf:
                segments.append(("".join(raw_buf), raw_origin, True))
                raw_buf = []
                raw_origin = end

        while i < L:
            ch = lexeme[i]
            if depth == 1:
                # Inside an interpolation body the outer matcher has already
                # validated content; we just skip until the closing `}`.
                if ch == "}":
                    segments.append((lexeme[block_start:i], block_start, False))
                    depth = 0
                    raw_origin = i + 1
                i += 1
                continue
            if ch == "\\" and i + 1 < L and lexeme[i + 1] in "{}":
                # Local escape: emit the literal brace, drop the backslash.
                raw_buf.append(lexeme[i + 1])
                i += 2
                continue
            if ch == "{":
                flush_raw(i)
                depth = 1
                block_start = i + 1
                i += 1
                continue
            raw_buf.append(ch)
            i += 1
        if raw_buf:
            segments.append(("".join(raw_buf), raw_origin, True))
        return segments

    def _tokenize_line(self, line: str, leading_spaces: int) -> None:
        """Tokenizes a single line of code."""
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
                    if j >= L or not (line[j].isalpha() or line[j] == "_"):
                        self._errors.append(
                            SyntaxError(
                                f"Expected member name after '.' at {self._filename}:{self._line_number}:{start + 1}"
                            )
                        )
                        i = L
                        continue
                    self._add_token(TokenDelimiter.DOT, ".", leading_spaces + start)
                elif run == 2:
                    # `..=` → RANGE_INCLUSIVE; `..<` is permanently rejected;
                    # otherwise `..` → RANGE.
                    if i < L and line[i] == "=":
                        i += 1
                        self._add_token(TokenOperator.RANGE_INCLUSIVE, "..=", leading_spaces + start)
                    elif i < L and line[i] == "<":
                        self._errors.append(
                            SyntaxError(
                                f"'..<' is not supported; use '..' or '..=' at "
                                f"{self._filename}:{self._line_number}:{start + 1}"
                            )
                        )
                        i = L
                        continue
                    else:
                        self._add_token(TokenOperator.RANGE, "..", leading_spaces + start)
                elif run == 3:
                    self._add_token(TokenLiteral.ELLIPSIS, "...", leading_spaces + start)
                else:
                    self._errors.append(
                        SyntaxError(
                            f"Invalid dot sequence '{'.' * run}' at {self._filename}:{self._line_number}:{start + 1}"
                        )
                    )
                    i = L
                    continue
                continue

            # String Interpolation. The matcher always returns or raises when called
            # on a backtick; no None branch.
            if ch == "`":
                try:
                    lexeme, new_i = self._match_string_interpolation(i, line)
                except SyntaxError as exc:
                    self._errors.append(exc)
                    i = L
                    continue
                try:
                    segments = self._match_string_interpolation_internals(lexeme) if lexeme else []
                except SyntaxError as exc:
                    self._errors.append(exc)
                    i = L
                    continue
                self._add_token(TokenDelimiter.BACKSTICK, "`", leading_spaces + i)
                self._add_token(TokenLiteral.STRING_TEMPLATE, lexeme, leading_spaces + new_i + 1)
                if lexeme:
                    if segments:
                        for body, column, is_raw_string in segments:
                            if not body:
                                continue
                            if is_raw_string:
                                self._add_token(TokenLiteral.STRING, body, leading_spaces + column + 1)
                            else:
                                self._tokenize_line(body, leading_spaces + column + 1)
                    else:
                        self._add_token(TokenLiteral.STRING, lexeme, leading_spaces + new_i + 1)
                else:
                    self._add_token(TokenLiteral.STRING, "", leading_spaces + i + 1)
                self._add_token(TokenDelimiter.BACKSTICK, "`", leading_spaces + new_i - 2)
                i = new_i
                continue

            # String Literals. _match_string_literal returns a tuple or raises;
            # on raise we record the error and skip the rest of the line so the
            # caller does not fall through to the unknown-character branch.
            if ch == "'":
                try:
                    lexeme, new_i = self._match_string_literal(i, line)
                except SyntaxError as exc:
                    self._errors.append(exc)
                    i = L
                    continue
                self._add_token(TokenLiteral.STRING, lexeme, leading_spaces + i)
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
                    self._errors.append(exc)
                    i = L
                    continue
                self._add_token(TokenLiteral.BYTE, lexeme, leading_spaces + i)
                i = new_i
                continue

            # Numeric Literals
            if ch.isdigit() or (ch == "." and i + 1 < L and line[i + 1].isdigit()):
                try:
                    num_result = self._match_numeric_literal(i, line)
                except SyntaxError as exc:
                    self._errors.append(exc)
                    i = L  # skip rest of malformed line; tokenize() raises ExceptionGroup
                    continue
                if num_result:
                    token_type, lexeme, new_i = num_result
                    self._add_token(token_type, lexeme, leading_spaces + i)
                    i = new_i
                    continue

            # Identifiers, Keywords, and Literals
            if self._is_ident_part(ch):
                # Math aliases (`∈`, `∧`, `∨`, `¬`, `∃`, `∀`, `λ`) are
                # keyword tokens, not identifier heads. Emit them as their
                # own token and resume scanning at the next character.
                if ch in KEYWORD_SPECIAL_MAP:
                    self._add_token(KEYWORD_SPECIAL_MAP[ch], ch, leading_spaces + i)
                    i += 1
                    continue
                start = i
                while i < L and self._is_ident_part(line[i]):
                    i += 1
                lexeme = line[start:i]

                column = leading_spaces + i - len(lexeme)

                token_type = self._match_special_literal(lexeme)
                if token_type is not None:
                    self._add_token(token_type, lexeme, column)
                    continue

                if lexeme and lexeme[0].isdigit():
                    self._errors.append(
                        SyntaxError(
                            f"Invalid identifier starting with a digit: '{lexeme}' at {self._filename}:{self._line_number}:{column + 1}"
                        )
                    )
                token_type = self._match_regular_keyword(lexeme, column)
                self._add_token(token_type, lexeme, column)
                continue

            # Operators and Delimiters
            op_result = self._match_operator(line, i)
            if op_result:
                lexeme, new_i = op_result
                self._add_token(OP_MAP[lexeme], lexeme, leading_spaces + i)
                i = new_i
                continue

            # If we reach here, it's an unknown character
            self._errors.append(
                SyntaxError(
                    f"Unknown character: '{ch}' at {self._filename}:{self._line_number}:{leading_spaces + i + 1}"
                )
            )
            i += 1

    def tokenize(self) -> list[Token]:
        """Tokenizes all input lines into a flat list of tokens.

        Emits INDENT/DEDENT pairs from the indentation stack, NEWLINE after
        each content line, and a final EOF. Raises ``ExceptionGroup`` if any
        lexing errors were collected.

        Returns:
            The complete token stream.
        """
        for line_number, raw_line in enumerate(self._lines, 1):
            self._line_number = line_number
            line = raw_line

            # Tabs are not allowed anywhere on the line
            if "\t" in line:
                self._errors.append(IndentationError(f"Tabs are not allowed. (line {line_number})"))

            # Find first non-space character
            i = 0
            while i < len(line) and line[i] == " ":
                i += 1

            # Skip blank lines and comment-only lines
            if i >= len(line) or (i < len(line) and line[i] == "#"):
                self._add_token(TokenIndentation.NEWLINE, "\n", len(line) + 1)
                continue

            leading_spaces = i

            # Handle INDENT/DEDENT (spaces only)
            if leading_spaces > self._indent_stack[-1]:
                self._indent_stack.append(leading_spaces)
                self._add_token(TokenIndentation.INDENT, " " * leading_spaces, 1)

            while leading_spaces < self._indent_stack[-1]:
                self._indent_stack.pop()
                self._add_token(TokenIndentation.DEDENT, "", 1)

            if leading_spaces != self._indent_stack[-1]:
                self._errors.append(
                    IndentationError(f"Unindent does not match any outer indentation level. (line {line_number})")
                )

            # Tokenize the actual line content (without leading indentation)
            content = line[leading_spaces:]
            self._tokenize_line(content, leading_spaces=leading_spaces)
            self._add_token(TokenIndentation.NEWLINE, "\n", len(line) - 1)

        # Close remaining indentations
        while len(self._indent_stack) > 1:
            self._indent_stack.pop()
            self._add_token(TokenIndentation.DEDENT, "", 1)

        self._add_token(TokenIndentation.EOF, "", 1)

        if self._errors:
            raise ExceptionGroup("Lexing errors occurred", self._errors)

        return self._tokens
