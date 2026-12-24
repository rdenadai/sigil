"""Indentation blocks and brackets: where the lexer emits INDENT, DEDENT and NEWLINE.

Line breaks and indentation have no meaning inside brackets, except in the
block of a ``match`` or ``handle`` expression that starts there.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.lexer.token import Token, TokenDelimiter, TokenIndentation, TokenKeyword, TokenOperator, TokenType


OPENING_BRACKETS = frozenset({TokenDelimiter.LPAREN, TokenDelimiter.LBRACKET, TokenDelimiter.LBRACE})
CLOSING_BRACKETS = frozenset({TokenDelimiter.RPAREN, TokenDelimiter.RBRACKET, TokenDelimiter.RBRACE})
# The only tokens that change the layout state. `:` and `?` find the end of a block header.
LAYOUT_OPERATORS = OPENING_BRACKETS | CLOSING_BRACKETS | {TokenDelimiter.COLON, TokenOperator.QUESTION}
_LINE_STARTS = frozenset({TokenIndentation.NEWLINE, TokenIndentation.INDENT, TokenIndentation.DEDENT})
BLOCK_EXPRESSIONS = frozenset({TokenKeyword.MATCH, TokenKeyword.HANDLE})
# A line that starts with one of these is never the rest of an expression, so a bracket open there was never closed.
STATEMENT_KEYWORDS = frozenset(
    {
        TokenKeyword.LET,
        TokenKeyword.CONST,
        TokenKeyword.FN,
        TokenKeyword.FUNCTION,
        TokenKeyword.ASYNC,
        TokenKeyword.CLASS,
        TokenKeyword.ABSTRACT,
        TokenKeyword.RECORD,
        TokenKeyword.ENUM,
        TokenKeyword.PROTOCOL,
        TokenKeyword.EFFECT,
        TokenKeyword.OVERRIDE,
        TokenKeyword.STATIC,
        TokenKeyword.PUB,
        TokenKeyword.IMPORT,
        TokenKeyword.FROM,
        TokenKeyword.EXPORT,
        TokenKeyword.MODULE,
        TokenKeyword.IF,
        TokenKeyword.ELSE,
        TokenKeyword.LOOP,
        TokenKeyword.FOR,
        TokenKeyword.CATCH,
        TokenKeyword.FINALLY,
        TokenKeyword.RETURN,
        TokenKeyword.YIELD,
        TokenKeyword.BREAK,
        TokenKeyword.CONTINUE,
        TokenKeyword.ASSERT,
    }
)


@dataclass(slots=True)
class _Bracket:
    # Each `match`/`handle` before its colon: its line's indentation, and its open ternaries, whose `:` does not end it.
    headers: list[list[int]] = field(default_factory=list)


class Layout:
    """Emit the layout tokens of one token list."""

    def __init__(self, filename: str, tokens: list[Token]):
        self._filename = filename
        self._tokens = tokens
        # The innermost construct is last: a list holds the indentation levels of a block, from its header's level.
        self._open: list[list[int] | _Bracket] = [[0]]
        self._header: tuple[int, int] | None = None  # Token count after a header's colon, and the header's level.
        # Whether the last line gives the value of a `match` or `handle`, and the blocks of such lines: the number of
        # open constructs and the indentation of each.
        self._has_value = False
        self._value_blocks: set[tuple[int, int]] = set()

    @property
    def in_brackets(self) -> bool:
        return isinstance(self._open[-1], _Bracket)

    def _emit(self, kind: TokenIndentation, value: str, line: int, column: int, end_column: int) -> None:
        self._tokens.append(Token(self._filename, line, column, kind, value, end_column))

    def start_line(self, line: int, indentation: int, first: TokenType | str | None) -> bool:
        """Emit the tokens before a code line; ``first`` is its first token or character. False: a bad unindent."""
        while True:
            levels = self._open[-1]
            if isinstance(levels, _Bracket):
                if first != "@" and first not in STATEMENT_KEYWORDS:
                    return True
                self._drop_brackets()
                continue
            nested = len(self._open) > 1
            if nested and first in {")", "]", "}"}:
                return True  # The bracket closes the block, wherever it stands.
            has_value, self._has_value = self._has_value, False
            if indentation > levels[-1]:
                levels.append(indentation)
                self._emit(TokenIndentation.INDENT, " " * indentation, line, 1, indentation + 1)
                if has_value:
                    self._value_blocks.add((len(self._open), indentation))
            while indentation < levels[-1] and len(levels) > 1:
                closed = len(self._open), levels.pop()
                self._emit(TokenIndentation.DEDENT, "", line, 1, 1)
                if closed in self._value_blocks:
                    self._value_blocks.remove(closed)
                    if first != ":" and indentation >= levels[-1] and not (nested and len(levels) == 1):
                        # Without this end, a line that starts with `[` or `-` would go on with the value.
                        # A line that starts with `:` ends the header that contains the value.
                        self._emit(TokenIndentation.NEWLINE, "\n", line, 1, 1)
            if nested and len(levels) == 1:
                self._open.pop()
                continue
            return indentation == levels[-1]

    def end_line(self, line: int, length: int) -> None:
        """Emit the NEWLINE of a code, blank or comment line, unless the line break has no meaning."""
        if self.in_brackets:
            if self._header is None or self._header[0] != len(self._tokens):
                return
            self._open.append([self._header[1]])
        self._emit(TokenIndentation.NEWLINE, "\n", line, length + 1, length + 2)

    def end_file(self, line: int) -> None:
        while self._open:
            if self.in_brackets:
                self._drop_brackets()
                continue
            levels = self._open.pop()
            assert isinstance(levels, list)
            for _ in levels[1:]:
                self._emit(TokenIndentation.DEDENT, "", line, 1, 1)
        self._emit(TokenIndentation.EOF, "", line, 1, 1)

    def _drop_brackets(self) -> None:
        """Forget brackets that are never closed, and end their line after its last token."""
        while self.in_brackets:
            self._open.pop()
        last = self._tokens[-1]
        column = last.end_column or last.column
        self._emit(TokenIndentation.NEWLINE, "\n", last.line, column, column + 1)

    def before_operator(self, kind: TokenType, line: int, index: int) -> None:
        """Follow brackets and header colons; a closing bracket first ends the blocks inside it."""
        current = self._open[-1]
        if kind in OPENING_BRACKETS:
            self._open.append(_Bracket())
        elif kind in CLOSING_BRACKETS:
            while len(self._open) > 1:
                closed = self._open.pop()
                if isinstance(closed, _Bracket):
                    break
                self._emit(TokenIndentation.NEWLINE, "\n", line, index + 1, index + 1)
                for _ in closed[1:]:
                    self._emit(TokenIndentation.DEDENT, "", line, index + 1, index + 1)
        elif isinstance(current, _Bracket) and current.headers:
            if kind == TokenOperator.QUESTION:
                current.headers[-1][1] += 1
            elif current.headers[-1][1]:
                current.headers[-1][1] -= 1
            else:
                self._header = len(self._tokens) + 1, current.headers.pop()[0]

    def block_expression(self, indentation: int) -> None:
        """Note a `match` or `handle` on a line with this indentation."""
        current = self._open[-1]
        if isinstance(current, _Bracket):
            current.headers.append([indentation, 0])
        else:
            self._has_value = len(self._tokens) > 1 and self._tokens[-2].type not in _LINE_STARTS

    def isolate(self) -> list[list[int] | _Bracket]:
        """Start the tokens of a string template, whose brackets do not pair with those around it."""
        around, self._open = self._open, [[0]]
        return around

    def restore(self, around: list[list[int] | _Bracket]) -> None:
        self._open = around
