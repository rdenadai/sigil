"""Format Sigil source line by line.

The lexer's INDENT and DEDENT tokens give each code line its depth, and the
lines of a bracket keep their relative depth. Comments are the text between a
line's last token and its end. There is no syntax tree: a result is accepted
only when it lexes to the same tokens and comments as the input.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.formatter.spacing import LAYOUT, join_units, line_units, same_tokens
from src.frontend.process import NativeFrontend
from src.lexer import Lexer, Token, TokenIndentation
from src.lexer.layout import BLOCK_EXPRESSIONS, CLOSING_BRACKETS, OPENING_BRACKETS
from src.parser import Parser

INDENT = "    "
OFF = "# sigil-fmt: off"
ON = "# sigil-fmt: on"


class FormatError(Exception):
    """The result would not lex to the input's tokens and comments: a formatter bug, so nothing is written."""


def format_source(source: str, filename: str = "<stdin>") -> str:
    """Return `source` in canonical form.

    Raises the lexer's or parser's ExceptionGroup when the source does not parse, and FormatError when the
    result would change the tokens or the comments.
    """
    lines = source.splitlines()
    frontend = NativeFrontend.configured()
    if frontend is None:
        tokens = Lexer(filename, lines).tokenize()
        Parser(tokens, lines).parse()
    else:
        parsed = frontend.parse(filename, source.encode(), tokens=True)
        frontend.require_ast(filename, parsed)
        tokens = parsed.tokens
    formatted = _format_lines(lines, tokens)
    try:
        formatted_lines = formatted.splitlines()
        relexed = (
            Lexer("<formatted>", formatted_lines).tokenize()
            if frontend is None
            else frontend.lex("<formatted>", formatted.encode())
        )
        same = _fingerprint(formatted_lines, relexed) == _fingerprint(lines, tokens)
    except ExceptionGroup:
        same = False
    if not same:
        raise FormatError(f"formatting '{filename}' would change its tokens; the file was left unchanged")
    return formatted


def _by_line(tokens: list[Token]) -> dict[int, list[Token]]:
    lines: dict[int, list[Token]] = {}
    for token in tokens:
        if token.type not in LAYOUT:
            lines.setdefault(token.line, []).append(token)
    return lines


def _comment(line: str, tokens: list[Token] | None) -> str:
    """The comment of a line, without the whitespace around it, or ''."""
    if tokens is None:
        return line.strip()
    return line[(tokens[-1].end_column or 1) - 1 :].strip()


def _fingerprint(lines: list[str], tokens: list[Token]) -> tuple[list[tuple[str, str]], list[str]]:
    """Tokens without blank-line NEWLINEs or indentation widths, and the comments in order."""
    signature: list[tuple[str, str]] = []
    for token in tokens:
        if token.type == TokenIndentation.NEWLINE and (not signature or signature[-1][0] == TokenIndentation.NEWLINE):
            continue
        signature.append((token.type, "" if token.type == TokenIndentation.INDENT else token.value))
    by_line = _by_line(tokens)
    comments = [_comment(line, by_line.get(number)) for number, line in enumerate(lines, 1)]
    return signature, [comment for comment in comments if comment]


@dataclass(slots=True)
class _Level:
    width: int  # Source indentation of the lines at this level.
    level: int
    brackets: int | None  # Brackets open where a block starts; None for the lines of a bracket.


def _levels(tokens: list[Token], widths: dict[int, int]) -> tuple[dict[int, int], dict[int, tuple[int, Token]]]:
    """The indentation level of every code line; for a line that continues a bracket, also its open brackets and the
    token before it.

    The lexer gives the level of a block. The lines of a bracket have no layout tokens, so theirs comes from the
    source: one level for each deeper width, and never left of the statement. The lexer compares widths where a
    `match` or `handle` block in brackets starts and ends, so the levels there must keep their order: the block is
    deeper than the line of its keyword, and the line after the block is not as deep as the block.
    """
    levels: dict[int, int] = {}
    continued: dict[int, tuple[int, Token]] = {}
    previous: Token | None = None
    stack = [_Level(0, 0, 0)]
    brackets = 0
    headers: list[tuple[int, int]] = []  # Open brackets and line level of each `match`/`handle` before its block.
    limit: int | None = None  # Deepest level of the line after a block.
    for token in tokens:
        if token.type == TokenIndentation.INDENT:
            width = len(token.value)
            while stack[-1].brackets is None and (brackets == 0 or stack[-1].width >= width):
                stack.pop()
            level = stack[-1].level
            while headers and headers[-1][0] >= brackets:
                level = max(level, headers.pop()[1])
            stack.append(_Level(width, level + 1, brackets))
        elif token.type == TokenIndentation.DEDENT:
            while (closed := stack.pop()).brackets is None:
                pass
            if token.line not in levels:
                limit = closed.level - 1
        elif token.type not in LAYOUT:
            if token.line not in levels:
                width = widths[token.line]
                block = next(entry.brackets for entry in reversed(stack) if entry.brackets is not None)
                while stack[-1].brackets is None and (brackets == block or stack[-1].width > width):
                    stack.pop()
                if brackets > block and width > stack[-1].width:
                    level = stack[-1].level + 1
                    stack.append(_Level(width, level if limit is None else min(level, limit), None))
                levels[token.line] = stack[-1].level
                if brackets > block and previous is not None:
                    continued[token.line] = brackets - block, previous
                limit = None
            if token.type in BLOCK_EXPRESSIONS:
                headers.append((brackets, levels[token.line]))
            brackets += (token.type in OPENING_BRACKETS) - (token.type in CLOSING_BRACKETS)
            previous = token
    return levels, continued


def _code(line: str, tokens: list[Token], depth: int = 0, before: Token | None = None) -> str:
    """The canonical text of a code line, its comment two spaces after the code."""
    start, end = tokens[0].column - 1, (tokens[-1].end_column or 1) - 1
    code = join_units(line_units(line, tokens), depth, before)
    if not same_tokens(code, tokens):
        code = line[start:end]  # Joining two tokens would make one: keep the line as written.
    comment = line[end:].strip()
    return f"{code}  {comment}" if comment else code


def _comment_level(column: int, stack: list[int], following: tuple[int, int] | None) -> int:
    """A comment line joins the deepest open level, or the next code line's, that starts at or before it."""
    candidates = list(enumerate(stack))
    if following is not None:
        candidates.append(following)
    return max((level for level, width in candidates if width <= column), default=0)


def _format_lines(lines: list[str], tokens: list[Token]) -> str:
    by_line = _by_line(tokens)
    widths = {number: len(lines[number - 1]) - len(lines[number - 1].lstrip(" ")) for number in by_line}
    levels, continued = _levels(tokens, widths)
    following: dict[int, tuple[int, int] | None] = {}
    after: tuple[int, int] | None = None
    for number in range(len(lines), 0, -1):
        following[number] = after
        if number in by_line:
            after = (levels[number], widths[number])

    out: list[str] = []
    stack: list[int] = []  # Source width of each level open at the last code line.
    blank = 0
    off = False
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped:
            if off:
                out.append(line)
            else:
                blank += 1
            continue
        if number in by_line:
            level = levels[number]
            stack = stack[:level] + [widths[number]]
            text = line[widths[number] :] if off else _code(line, by_line[number], *continued.get(number, ()))
        else:
            level = _comment_level(len(line) - len(line.lstrip()), stack, following[number])
            off = off and stripped != ON
            text = line.lstrip() if off else stripped
        if out and blank:
            out.extend([""] * min(blank, 2 if level == 0 else 1))
        blank = 0
        out.append(INDENT * level + text)
        off = off or stripped == OFF
    return "".join(f"{line}\n" for line in out)
