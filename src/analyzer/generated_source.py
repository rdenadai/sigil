"""Select the parser used for source synthesized by the semantic analyzer."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from src.lexer import Lexer
from src.parser import Parser

SourceParser = Callable[[str, list[str]], dict[str, Any]]


def _parse_python(filename: str, lines: list[str]) -> dict[str, Any]:
    return Parser(Lexer(filename, lines).tokenize(), lines).parse()


_active: ContextVar[SourceParser] = ContextVar("generated_source_parser", default=_parse_python)


def source_parser() -> SourceParser:
    return _active.get()


def parse_generated(filename: str, lines: list[str]) -> dict[str, Any]:
    return source_parser()(filename, lines)


@contextmanager
def using_source_parser(parser: SourceParser) -> Iterator[None]:
    token = _active.set(parser)
    try:
        yield
    finally:
        _active.reset(token)
