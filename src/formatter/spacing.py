"""Canonical spacing between the tokens of one source line.

Each gap between two tokens becomes one space or none. A rule below decides
the gaps it knows about; every other gap keeps the source's choice between
"some space" and "no space", so the formatter never guesses at syntax it does
not model.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from src.frontend.process import NativeFrontend
from src.lexer import (
    Lexer,
    Token,
    TokenAnnotationTypes,
    TokenDelimiter,
    TokenIdentifier,
    TokenIndentation,
    TokenKeyword,
    TokenLiteral,
    TokenOperator,
)
from src.lexer.lexer import BEFORE_METHOD_NAME

LAYOUT = frozenset(TokenIndentation)

# Operators with exactly one space on each side. `=` is only spaced outside brackets, so `f(name=1)` keeps its
# own style.
_BINARY = frozenset(
    {
        TokenOperator.EQUAL_EQUAL,
        TokenOperator.NOT_EQUAL,
        TokenOperator.LESS,
        TokenOperator.LESS_EQUAL,
        TokenOperator.GREATER,
        TokenOperator.GREATER_EQUAL,
        TokenOperator.ARROW,
        TokenOperator.DOUBLE_ARROW,
        TokenOperator.WALRUS,
        TokenOperator.PIPE,
        TokenOperator.COALESCE,
        TokenOperator.QUESTION,
        TokenOperator.DIVIDE,
        TokenOperator.FLOOR_DIV,
        TokenOperator.MOD,
        TokenOperator.AMPERSAND,
        TokenOperator.BAR,
        TokenOperator.CARET,
        TokenOperator.SHIFT_LEFT,
        TokenOperator.SHIFT_RIGHT,
        TokenOperator.PLUS_EQUAL,
        TokenOperator.MINUS_EQUAL,
        TokenOperator.MULTIPLY_EQUAL,
        TokenOperator.DIV_EQUAL,
        TokenOperator.FLOOR_DIV_EQUAL,
        TokenOperator.MOD_EQUAL,
        TokenOperator.POWER_EQUAL,
        TokenOperator.AND_EQUAL,
        TokenOperator.OR_EQUAL,
        TokenOperator.XOR_EQUAL,
        TokenOperator.SHIFT_LEFT_EQUAL,
        TokenOperator.SHIFT_RIGHT_EQUAL,
    }
)
# Binary after an operand, prefix otherwise: `a - b` but `-b`, `f(-1)`, `return -x`.
_CONTEXTUAL = frozenset({TokenOperator.PLUS, TokenOperator.MINUS, TokenOperator.MULTIPLY, TokenOperator.POWER})
_PREFIX = frozenset({TokenOperator.TILDE, TokenOperator.EXCLAMATION})
_OPERAND_END = frozenset(
    (set(TokenLiteral) - {TokenLiteral.ELLIPSIS})
    | {
        TokenIdentifier.IDENTIFIER,
        TokenIdentifier.PLACEHOLDER,
        TokenDelimiter.RPAREN,
        TokenDelimiter.RBRACKET,
        TokenDelimiter.RBRACE,
        TokenKeyword.SELF,
        TokenKeyword.SUPER,
        TokenKeyword.SELF_TYPE,
    }
)
# Names a call or an index can follow: `print (x)` becomes `print(x)`.
_CALLEE_END = frozenset(
    set(TokenAnnotationTypes)
    | {
        TokenIdentifier.IDENTIFIER,
        TokenDelimiter.RPAREN,
        TokenDelimiter.RBRACKET,
        TokenKeyword.SELF,
        TokenKeyword.SUPER,
        TokenKeyword.SELF_TYPE,
        TokenKeyword.MAIN,
    }
)
_OPENERS = frozenset({TokenDelimiter.LPAREN, TokenDelimiter.LBRACKET, TokenDelimiter.LBRACE})
_CLOSERS = frozenset({TokenDelimiter.RPAREN, TokenDelimiter.RBRACKET, TokenDelimiter.RBRACE})
# A contract clause, such as `requires (a or b) != c`, is no call. Its word is a name in every other place, as is the
# `where` of a refinement type.
_CLAUSES = frozenset({"requires", "ensures", "invariant", "decreases"})
_AFTER_CLAUSE = frozenset({TokenDelimiter.LPAREN, TokenOperator.MINUS})
_NO_SPACE_BEFORE = frozenset(
    {TokenDelimiter.COMMA, TokenDelimiter.RPAREN, TokenDelimiter.RBRACKET, TokenDelimiter.DOT, TokenOperator.SAFE_DOT}
)
_NO_SPACE_AFTER = frozenset(
    {TokenDelimiter.LPAREN, TokenDelimiter.LBRACKET, TokenDelimiter.DOT, TokenOperator.SAFE_DOT}
)


@dataclass(frozen=True, slots=True)
class Unit:
    """One token as written, or a whole string template, which the formatter copies verbatim."""

    text: str
    token: Token
    spaced_before: bool  # Whether the source had whitespace before this unit.


def line_units(line: str, tokens: list[Token]) -> list[Unit]:
    """Split one line's tokens into units; `tokens` holds no layout tokens."""
    units: list[Unit] = []
    end = -1
    index = 0
    while index < len(tokens):
        token = tokens[index]
        start = token.column - 1
        if token.type == TokenDelimiter.BACKSTICK:
            # The template body is the next token; skip every token up to the closing backtick.
            body = tokens[index + 1]
            stop = start + len(body.value) + 2
            index += 1
            while tokens[index].type != TokenDelimiter.BACKSTICK or tokens[index].column != stop:
                index += 1
            units.append(Unit(line[start:stop], body, end >= 0 and start > end))
        else:
            stop = (token.end_column or token.column + len(token.value)) - 1
            if type(token.type) is TokenKeyword and index > 0 and tokens[index - 1].type in BEFORE_METHOD_NAME:
                token = replace(token, type=TokenIdentifier.IDENTIFIER)
            units.append(Unit(line[start:stop], token, end >= 0 and start > end))
        end = stop
        index += 1
    return units


def ends_operand(token: Token) -> bool:
    """Whether `+`, `-`, `*` or `**` after this token is binary; a string template ends with its backtick."""
    return token.type in _OPERAND_END or token.type == TokenDelimiter.BACKSTICK


def join_units(units: list[Unit], depth: int, before: Token | None) -> str:
    """Return the code of one line with canonical spacing.

    A line that continues a bracket starts at the ``depth`` of its open brackets, after the token ``before``.
    """
    parts: list[str] = []
    ternaries: dict[int, int] = {}  # Pending `?` per bracket depth; the matching `:` is spaced.
    previous: Unit | None = None
    previous_binary = False
    clause = _clause_word(units) if before is None else None
    for unit in units:
        kind = unit.token.type
        binary = kind in _BINARY or (kind == TokenOperator.EQUAL and depth == 0)
        if kind in _CONTEXTUAL:
            last = before if previous is None else previous.token
            binary = last is not None and ends_operand(last)
        starts_clause = clause is not None and previous is clause and unit.spaced_before and kind in _AFTER_CLAUSE
        if kind == TokenOperator.QUESTION:
            ternaries[depth] = ternaries.get(depth, 0) + 1
        elif kind == TokenDelimiter.COLON and ternaries.get(depth, 0):
            ternaries[depth] -= 1
            binary = True
        if starts_clause:
            parts.append(" ")
            binary = False
        elif previous is not None:
            parts.append(_gap(previous, previous_binary, unit, binary))
        parts.append(unit.text)
        if kind in _OPENERS:
            depth += 1
        elif kind in _CLOSERS:
            depth = max(depth - 1, 0)
        previous, previous_binary = unit, binary
    return "".join(parts)


def _clause_word(units: list[Unit]) -> Unit | None:
    """Return the word that a condition follows, in the first line of a statement."""
    if units and units[0].text in _CLAUSES:
        return units[0]
    if any(unit.token.type == TokenKeyword.TYPE for unit in units[:2]):
        return next((unit for unit in units if unit.text == "where"), None)
    return None


def _gap(left: Unit, left_binary: bool, right: Unit, right_binary: bool) -> str:
    before, after = left.token.type, right.token.type
    if after in _NO_SPACE_BEFORE or (after == TokenDelimiter.COLON and not right_binary):
        return ""
    if before in _NO_SPACE_AFTER:
        return ""
    if before in (TokenDelimiter.COMMA, TokenDelimiter.COLON) or left_binary or right_binary:
        return " "
    if before in _PREFIX or before in _CONTEXTUAL:
        return ""
    if after in (TokenDelimiter.LPAREN, TokenDelimiter.LBRACKET) and before in _CALLEE_END:
        return ""
    return " " if right.spaced_before else ""


def same_tokens(code: str, tokens: list[Token]) -> bool:
    """Whether `code`, lexed alone, gives the same tokens; a removed space could join two tokens into one."""
    frontend = NativeFrontend.configured()
    try:
        relexed = Lexer("<line>", [code]).tokenize() if frontend is None else frontend.lex("<line>", code.encode())
    except ExceptionGroup:
        return False
    found = [(token.type, token.value) for token in relexed if token.type not in LAYOUT]
    return found == [(token.type, token.value) for token in tokens]
