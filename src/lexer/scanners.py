"""Pure scanner helpers for numeric, byte, char, string, and template literals.

These functions do not depend on ``Lexer`` state. The numeric dispatcher
takes the source filename and line number explicitly so it can raise
``SyntaxError`` with the same diagnostic format the lexer used to emit
inline.
"""

import ast

from src.lexer.token import TokenLiteral


def match_special_literal(lexeme: str) -> TokenLiteral | None:
    """Return BOOLEAN for ``true``/``false``, None for ``None``, else None."""
    if lexeme in {"true", "false"}:
        return TokenLiteral.BOOLEAN
    if lexeme == "None":
        return TokenLiteral.NONE
    return None


def decode_string_value(raw: str) -> str:
    """Decode Sigil string escapes and reject invalid Unicode scalars."""
    escapes = {"\\": "\\", "'": "'", "n": "\n", "r": "\r", "t": "\t", "0": "\0"}
    decoded: list[str] = []
    index = 0
    while index < len(raw):
        if raw[index] != "\\":
            decoded.append(raw[index])
            index += 1
            continue
        index += 1
        if index >= len(raw):
            raise ValueError("unterminated escape")
        escape = raw[index]
        if escape in escapes:
            decoded.append(escapes[escape])
            index += 1
            continue
        if escape == "u" and index + 1 < len(raw) and raw[index + 1] == "{":
            end = raw.find("}", index + 2)
            digits = raw[index + 2 : end] if end >= 0 else ""
            if not 1 <= len(digits) <= 6 or not all(digit in "0123456789abcdefABCDEF" for digit in digits):
                raise ValueError("invalid Unicode escape")
            codepoint = int(digits, 16)
            if codepoint > 0x10FFFF or 0xD800 <= codepoint <= 0xDFFF:
                raise ValueError("invalid Unicode scalar")
            decoded.append(chr(codepoint))
            index = end + 1
            continue
        raise ValueError(f"unsupported escape \\{escape}")
    decoded_value = "".join(decoded)
    if any(0xD800 <= ord(character) <= 0xDFFF for character in decoded_value):
        raise ValueError("string literal contains a Unicode surrogate")
    return decoded_value


def match_integer_literal(lexeme: str) -> TokenLiteral | None:
    """Return INTEGER if ``lexeme`` is a valid integer, else None.

    Accepts decimal and prefixed forms (``0x``/``0o``/``0b``), with
    single underscores between digits. Rejects leading/trailing/double
    underscores.
    """
    if len(lexeme) > 2 and lexeme[0] == "0" and lexeme[1] in "xXoObB":
        digits = {"x": "0123456789abcdefABCDEF", "o": "01234567", "b": "01"}[lexeme[1].lower()]
        if not _separators_between_digits(lexeme[2:], digits):
            return None
    elif not _separators_between_digits(lexeme, "0123456789"):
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


def valid_exponent(exponent: str) -> bool:
    """Return True if ``exponent`` is non-empty digits with optional +/- sign."""
    return exponent != "" and exponent.lstrip("+-").isdigit()


def _separators_between_digits(value: str, digits: str) -> bool:
    return all(
        character != "_"
        or (index > 0 and value[index - 1] in digits and index + 1 < len(value) and value[index + 1] in digits)
        for index, character in enumerate(value)
    )


def match_float_literal(lexeme: str) -> TokenLiteral | None:
    """Return FLOAT if ``lexeme`` is a valid float, else None.

    Accepts forms with a decimal point (``1.0``, ``.5``) or an exponent
    (``1e3``, ``1.0e+3``), with single underscores between digits.
    """
    if not _separators_between_digits(lexeme, "0123456789"):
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
            return TokenLiteral.FLOAT if valid_exponent(exponent) else None

        if whole.isdigit() or fraction.isdigit():
            return TokenLiteral.FLOAT
        return None

    if "e" in number.lower():
        base, _, exponent = number.lower().partition("e")
        if base.isdigit() and valid_exponent(exponent):
            return TokenLiteral.FLOAT
        return None

    return None


def match_complex_literal(lexeme: str) -> TokenLiteral | None:
    """Return COMPLEX if ``lexeme`` ends in ``i`` with a valid numeric body, else None."""
    if lexeme.endswith("i"):
        number = lexeme[:-1]
        if match_integer_literal(number) is not None or match_float_literal(number) is not None:
            return TokenLiteral.COMPLEX
    return None


def match_char_literal(i: int, line: str) -> tuple[str, int]:
    """Match a ``c'...'`` character literal and return its body."""
    if line[i] != "c" or i + 1 >= len(line) or line[i + 1] != "'":
        raise AssertionError("match_char_literal called with non-char prefix")
    start = i + 2
    j = start
    while j < len(line):
        if line[j] == "\\" and j + 1 < len(line):
            j += 2
            continue
        if line[j] == "'":
            value = line[start:j]
            if not value:
                raise SyntaxError(f"Empty char literal at column {i + 1}")
            return value, j + 1
        j += 1
    raise SyntaxError(f"Unterminated char literal starting at column {i + 1}")


def decode_char_literal(value: str) -> str:
    """Decode a char body, including Sigil's ``\\u{...}`` escape form."""
    if value.startswith("\\u{") and value.endswith("}"):
        try:
            codepoint = int(value[3:-1], 16)
            if codepoint > 0x10FFFF or 0xD800 <= codepoint <= 0xDFFF:
                raise ValueError
            decoded = chr(codepoint)
        except (TypeError, ValueError):
            raise ValueError("invalid Unicode escape") from None
    else:
        if "\\x" in value:
            raise ValueError("unsupported escape \\x in char literal")
        try:
            decoded = ast.literal_eval(f"'{value}'")
        except (SyntaxError, ValueError):
            raise ValueError("invalid char literal") from None
    if len(decoded) != 1:
        raise ValueError("char literal must decode to exactly one character")
    codepoint = ord(decoded)
    if 0xD800 <= codepoint <= 0xDFFF:
        raise ValueError("char literal must be a valid Unicode scalar")
    return decoded


def match_numeric_literal(
    i: int,
    line: str,
    *,
    filename: str,
    line_number: int,
) -> tuple[TokenLiteral, str, int] | None:
    """Scan a numeric literal starting at position ``i``.

    Returns ``(type, lexeme, end)`` or None when ``line[i]`` is not a numeric
    head. Raises ``SyntaxError`` if the scanned text is not a valid numeric
    literal.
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
        if (token_type := match_integer_literal(lexeme)) is not None:
            return (token_type, lexeme, i)
        raise SyntaxError(f"Invalid numeric literal: '{lexeme}' at {filename}:{line_number}:{start + 1}")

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
            while i < L and (line[i].isalnum() or line[i] == "_" or ord(line[i]) > 127):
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
    if (token_type := match_complex_literal(lexeme)) is not None:
        return (token_type, lexeme, i)
    if (token_type := match_float_literal(lexeme)) is not None:
        return (token_type, lexeme, i)
    if (token_type := match_integer_literal(lexeme)) is not None:
        return (token_type, lexeme, i)

    raise SyntaxError(f"Invalid numeric literal: '{lexeme}' at {filename}:{line_number}:{start + 1}")


def match_byte_literal(i: int, line: str) -> tuple[str, int]:
    """Match a ``b'...'`` byte literal starting at ``line[i]`` (must be ``b``).

    Returns ``(lexeme, new_i)`` on success or raises ``SyntaxError`` on an
    unterminated literal.
    """
    if line[i] != "b" or i + 1 >= len(line) or line[i + 1] != "'":
        raise AssertionError("match_byte_literal called with non-byte prefix")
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


def match_string_literal(i: int, line: str) -> tuple[str, int]:
    """Match a single-quoted string literal starting at ``line[i]``.

    Returns ``(lexeme, new_i)`` on success or raises ``SyntaxError`` on an
    unterminated literal.
    """
    if line[i] != "'":
        raise AssertionError("match_string_literal called with non-quote")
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


def match_string_interpolation(i: int, line: str) -> tuple[str, int] | None:
    """Match a backtick template starting at ``line[i]`` (must be `` ` ``).

    Tracks `{` depth so:
    - nested `{` raises,
    - empty/whitespace-only body raises,
    - `\\{` / `\\}` inside a body raise,
    - a backtick inside `{ ... }` raises (no nested templates).

    The body returned is unchanged; escapes and segments are resolved by
    ``match_string_interpolation_internals``.
    """
    if line[i] != "`":
        raise AssertionError("match_string_interpolation called with non-backtick")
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
                assert block_start is not None
                raise SyntaxError(f"Empty interpolation body at column {block_start - 1}")
            depth = 0
            block_start = None
            j += 1
            continue

        if depth == 1 and block_start is not None and not ch.isspace():
            block_has_content = True

        j += 1

    raise SyntaxError(f"Unterminated string interpolation starting at column {i}")


def match_string_interpolation_internals(lexeme: str) -> list[tuple[str, int, bool]]:
    """Split a template body into ordered ``(text, column, is_raw_string)`` segments.

    Outside ``{ ... }`` blocks, ``\\{`` emits literal ``{`` and ``\\}`` emits
    literal ``}`` into the surrounding STRING. Inside ``{ ... }`` blocks,
    escapes are invalid (rejected by the outer matcher before reaching
    here). The interpolation body itself is returned with
    ``is_raw_string=False`` for the caller to tokenize recursively.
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


__all__ = [
    "match_byte_literal",
    "match_char_literal",
    "decode_char_literal",
    "decode_string_value",
    "match_complex_literal",
    "match_float_literal",
    "match_integer_literal",
    "match_numeric_literal",
    "match_special_literal",
    "match_string_interpolation",
    "match_string_interpolation_internals",
    "match_string_literal",
    "valid_exponent",
]
