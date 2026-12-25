"""Pure scanner helpers for numeric, byte, char, string, and template literals.

Scanner errors carry a column relative to the input slice. The lexer
translates it into an absolute source location.
"""

import ast
import re

from src.lexer.token import TokenLiteral


def _syntax_error(message: str, index: int) -> SyntaxError:
    return SyntaxError(message, (None, None, index + 1, None))


_CUSTOM_NUMERIC_BODY = re.compile(
    r"(?:0[xX][0-9a-fA-F](?:_?[0-9a-fA-F])*|0[oO][0-7](?:_?[0-7])*|0[bB][01](?:_?[01])*|"
    r"(?:[0-9](?:_?[0-9])*(?:\.(?:[0-9](?:_?[0-9])*)?)?(?:[eE][+-]?[0-9](?:_?[0-9])*)?|"
    r"\.[0-9](?:_?[0-9])*(?:[eE][+-]?[0-9](?:_?[0-9])*)?))"
)


def split_custom_numeric_literal(lexeme: str) -> tuple[str, str]:
    """Split a scanner-validated custom numeric token into body and suffix."""
    match = _CUSTOM_NUMERIC_BODY.match(lexeme)
    if match is None or match.end() == len(lexeme):
        raise ValueError(f"Invalid custom numeric literal '{lexeme}'")
    return lexeme[: match.end()], lexeme[match.end() :]


def is_custom_numeric_suffix(lexeme: str) -> bool:
    """Return whether ``lexeme`` follows numeric-suffix identifier rules."""
    return (
        bool(lexeme)
        and lexeme[0].isalpha()
        and all(character.isalpha() or "0" <= character <= "9" or character == "_" for character in lexeme[1:])
    )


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
        hint = "; write the character as \\u{HEX}" if escape in "xuU" else ""
        raise ValueError(f"unsupported escape \\{escape}{hint}")
    decoded_value = "".join(decoded)
    if any(0xD800 <= ord(character) <= 0xDFFF for character in decoded_value):
        raise ValueError("invalid Unicode scalar")
    return decoded_value


def decode_integer_literal(lexeme: str) -> int:
    text = lexeme.replace("_", "")
    unsigned = text.lstrip("+-")
    if unsigned.lower().startswith(("0x", "0o", "0b")):
        return int(text, 0)
    digits = unsigned.lstrip("0") or "0"
    return int(("-" if text.startswith("-") else "") + digits, 10)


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
                raise _syntax_error("Empty char literal", i)
            return value, j + 1
        j += 1
    raise _syntax_error("Unterminated char literal", i)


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


def match_numeric_literal(i: int, line: str) -> tuple[TokenLiteral, str, int] | None:
    """Scan a numeric literal starting at position ``i``.

    Returns ``(type, lexeme, end)`` or None when ``line[i]`` is not a numeric
    head. Raises ``SyntaxError`` if the scanned text is not a valid numeric
    literal.
    """
    start = i
    length = len(line)

    def identifier_end(index: int) -> int:
        while index < length and (line[index].isalnum() or line[index] == "_"):
            index += 1
        return index

    def digit_sequence_end(index: int, valid_digits: str) -> int:
        while index < length:
            if line[index] in valid_digits:
                index += 1
            elif line[index] == "_" and index + 1 < length and line[index + 1] in valid_digits:
                index += 1
            else:
                break
        return index

    if i + 1 < length and line[i] == "0" and line[i + 1] in "xXoObB":
        base_marker = line[i + 1].lower()
        valid_digits = {
            "x": "0123456789abcdefABCDEF",
            "o": "01234567",
            "b": "01",
        }[base_marker]
        i = digit_sequence_end(i + 2, valid_digits)
        number = line[start:i]
        if match_integer_literal(number) is None:
            candidate_end = identifier_end(i)
            candidate = line[start:candidate_end]
            raise _syntax_error(f"Invalid numeric literal: '{candidate}'", start)
        if i < length and line[i].isdigit():
            candidate_end = digit_sequence_end(i, "0123456789")
            candidate = line[start:candidate_end]
            raise _syntax_error(f"Invalid numeric literal: '{candidate}'", start)
    else:
        if line[i] == ".":
            i += 1
            i = digit_sequence_end(i, "0123456789")
        else:
            i = digit_sequence_end(i, "0123456789")
            if i < length and line[i] == "." and not line.startswith("..", i):
                i += 1
                i = digit_sequence_end(i, "0123456789")

        if i < length and line[i] in "eE":
            exponent_end = i + 1
            if exponent_end < length and line[exponent_end] in "+-":
                exponent_end += 1
            if exponent_end < length and line[exponent_end].isdigit():
                i = digit_sequence_end(exponent_end, "0123456789")
            elif (
                exponent_end > i + 1
                or (exponent_end < length and line[exponent_end] == "_")
                or (exponent_end < length and not line[exponent_end].isalpha())
            ):
                candidate_end = identifier_end(i)
                candidate = line[start : max(exponent_end, candidate_end)]
                raise _syntax_error(f"Invalid numeric literal: '{candidate}'", start)

    number = line[start:i]
    if not number or number == ".":
        return None
    token_type = match_float_literal(number) or match_integer_literal(number)
    if token_type is None:
        raise _syntax_error(f"Invalid numeric literal: '{number}'", start)

    if i < length and line[i] == "_":
        candidate_end = identifier_end(i)
        candidate = line[start:candidate_end]
        raise _syntax_error(f"Invalid numeric literal: '{candidate}'", start)
    if i < length and ord(line[i]) > 127 and not line[i].isalpha():
        raise _syntax_error("Invalid numeric suffix", i)

    suffix_end = identifier_end(i) if i < length and line[i].isalpha() else i
    suffix = line[i:suffix_end]
    if suffix.startswith("_"):
        raise _syntax_error(f"Invalid numeric literal: '{line[start:suffix_end]}'", start)
    if suffix:
        if suffix_end < length and ord(line[suffix_end]) > 127 and not line[suffix_end].isalnum():
            raise _syntax_error("Invalid numeric suffix", suffix_end)
        lexeme = line[start:suffix_end]
        if not is_custom_numeric_suffix(suffix):
            raise _syntax_error(f"Invalid numeric suffix: '{suffix}'", i)
        if suffix == "i":
            return TokenLiteral.COMPLEX, lexeme, suffix_end
        return TokenLiteral.CUSTOM_NUMERIC, lexeme, suffix_end
    return token_type, number, i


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
    raise _syntax_error("Unterminated byte literal", i)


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
    raise _syntax_error("Unterminated string literal", i)


def match_raw_string_literal(i: int, line: str) -> tuple[str, int]:
    """Match ``r'...'`` or ``r"..."``, whose ``\\`` is a plain character, and return its text and its end.

    The text is that of the same literal without the ``r``, so later stages know only one kind.
    """
    end = line.find(line[i + 1], i + 2)
    if end < 0:
        raise _syntax_error("Unterminated string literal", i)
    return line[i + 2 : end].replace("\\", "\\\\").replace("'", "\\'"), end + 1


def match_string_interpolation(i: int, line: str) -> tuple[str, int]:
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
                raise _syntax_error("Escape not allowed inside interpolation body", j)
            j += 2
            continue
        if ch == "\\" and depth == 0 and line[j + 1 : j + 2] == "\\":
            j += 2  # A backslash itself, which does not escape what follows it.
            continue

        if ch == "`":
            if depth == 1:
                raise _syntax_error("Backtick not allowed inside interpolation body", j)
            return line[body_start:j], j + 1

        if ch == "{":
            if depth == 1:
                raise _syntax_error("Nested braces in interpolation", j)
            depth = 1
            block_start = j + 1
            block_has_content = False
            j += 1
            continue

        if ch == "}" and depth == 1:
            if not block_has_content:
                assert block_start is not None
                raise _syntax_error("Empty interpolation body", block_start - 1)
            depth = 0
            block_start = None
            j += 1
            continue

        if depth == 1 and block_start is not None and not ch.isspace():
            block_has_content = True

        j += 1

    raise _syntax_error("Unterminated string interpolation", i)


def match_string_interpolation_internals(lexeme: str) -> list[tuple[str, int, bool]]:
    """Split a template body into ordered ``(text, column, is_raw_string)`` segments.

    Outside ``{ ... }`` blocks, ``\\{`` emits literal ``{`` and ``\\}`` emits
    literal ``}`` into the surrounding STRING. Inside ``{ ... }`` blocks,
    escapes are invalid (rejected by the outer matcher before reaching
    here). The interpolation body itself is returned with
    ``is_raw_string=False`` for the caller to tokenize recursively.

    An empty raw segment separates adjacent interpolations, so that the
    parser does not read ``{a}{-b}`` as ``a - b``.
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
        if ch == "\\" and lexeme[i + 1 : i + 2] == "\\":
            raw_buf += "\\\\"  # The parser reads the escape.
            i += 2
            continue
        if ch == "{":
            if segments and not raw_buf:
                segments.append(("", i, True))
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
    "match_raw_string_literal",
    "match_special_literal",
    "match_string_interpolation",
    "match_string_interpolation_internals",
    "match_string_literal",
    "valid_exponent",
]
