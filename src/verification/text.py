"""Strings: a length, and a number that tells two strings of one length apart.

No program makes 2^64 strings, so every run can give a number to each of its own. A literal has one that is known here,
and the empty string is the only one with the length 0. The solver knows nothing else of the characters.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from src.analyzer.symbols import VariableSymbol
from src.analyzer.types import BYTE, INT64, STRING
from src.lexer.scanners import decode_string_value
from src.parser.schema import ASTNode, ASTType
from src.verification.program import NotModelled
from src.verification.script import MOST_LENGTH, Script, Sum, Term, Value, constant


def _string(length: Value, identity: Value) -> Sum:
    return Sum(STRING, constant(0, BYTE), ((length, identity),))


class TextMixin:
    script: Script
    path: str

    def _text(self, text: str) -> Sum:
        number = self.script.texts.setdefault(text, len(self.script.texts))
        return _string(constant(len(text), INT64), constant(number, INT64))

    def _literal(self, node: ASTNode) -> Sum:
        return self._text(decode_string_value(str(node.value)))

    def _constant_text(self, symbol: object) -> Sum | None:
        """The string of a constant of a module."""
        if isinstance(symbol, VariableSymbol) and symbol.is_const and isinstance(symbol.compile_time_value, str):
            return self._text(symbol.compile_time_value)
        return None

    def _unknown_text(self: Any) -> Sum:
        length, identity = self.script.declare(INT64), self.script.declare(INT64)
        self._state(self._within(length, constant(MOST_LENGTH + 1, INT64)))
        empty, first = (self.script.compare("==", value, constant(0, INT64)).term for value in (length, identity))
        self._state(self.script.either(self.script.negated(empty), first))
        return _string(length, identity)

    @staticmethod
    def _text_length(value: Sum) -> Term:
        return (value.fields[0] or ())[0]

    def _template(self: Any, node: ASTNode) -> Sum:
        """A text with values in it, of which nothing is known. The values are followed, because they can stop."""
        if all(part.type == ASTType.STRING_LITERAL for part in node.children):
            return self._text("".join(decode_string_value(str(part.value)) for part in node.children))  # type: ignore[no-any-return]
        self._printed(node)
        return self._unknown_text()  # type: ignore[no-any-return]

    def _attempt(self: Any, follow: Callable[[], None]) -> None:
        """Take the facts of a condition, or fewer of them when a part of it has no translation, as many of strings."""
        before = self.path, self.cells, self._site, self._trusting, self.loops, self.inside
        frame, opened, watching = getattr(self, "frame", None), list(self._open), list(self._watching)
        try:
            follow()
        except NotModelled:
            self.path, self.cells, self._site, self._trusting, self.loops, self.inside = before
            self._open, self._watching = opened, watching
            if frame is not None:
                self.frame = frame


__all__ = ["TextMixin"]
