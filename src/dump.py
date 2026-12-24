"""Text of tokens, syntax trees and analysis results for `--verbose` and the files in `build/`."""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from reprlib import Repr
from typing import Any

_WIDTH = 100
_BRACKETS: dict[type, tuple[str, str]] = {list: ("[", "]"), tuple: ("(", ")"), set: ("{", "}"), dict: ("{", "}")}


class _BoundedDump(Repr):
    def repr1(self, value: object, level: int) -> str:
        if isinstance(value, dict):
            # AnalysisResult is a dict subclass.
            return self.repr_dict(value, level)
        if is_dataclass(value) and not isinstance(value, type):
            if level <= 0:
                return self.fillvalue
            contents = ", ".join(
                f"{field.name}={self.repr1(getattr(value, field.name), level - 1)}"
                for field in fields(value)
                if field.repr
            )
            return f"{type(value).__name__}({contents})"
        return super().repr1(value, level)


def dump(value: object, *, pretty: bool = False) -> str:
    try:
        if not pretty:
            return repr(value)
        lines = [""]
        _write(value, 0, lines, set())
        return "\n".join(lines)
    except RecursionError:
        return _BoundedDump(maxlevel=16).repr(value)


def _parts(value: Any) -> tuple[str, str, list[tuple[str, object]]] | None:
    """The brackets and the named members of a value, or None if its own `repr` is its text."""
    if is_dataclass(value) and not isinstance(value, type) and hasattr(type(value).__repr__, "__wrapped__"):
        members = [(f"{field.name}=", getattr(value, field.name)) for field in fields(value) if field.repr]
        return f"{type(value).__name__}(", ")", members
    if isinstance(value, dict):
        return "{", "}", [(f"{key!r}: ", member) for key, member in value.items()]
    if type(value) in _BRACKETS and value:
        opening, closing = _BRACKETS[type(value)]
        if type(value) is tuple and len(value) == 1:
            closing = ",)"
        return opening, closing, [("", member) for member in value]
    return None


def _flat(value: object, room: int, active: set[int]) -> str | None:
    """The text on one line, or None as soon as it is longer than `room`. This bounds the work for each node."""
    parts = _parts(value)
    if parts is None:
        text = repr(value)
        return text if len(text) <= room else None
    if id(value) in active:
        return "..."
    opening, closing, members = parts
    active.add(id(value))
    try:
        texts = []
        room -= len(opening) + len(closing)
        for label, member in members:
            part = _flat(member, room - len(label), active)
            if part is None:
                return None
            texts.append(label + part)
            room -= len(label) + len(part) + 2
        return opening + ", ".join(texts) + closing
    finally:
        active.remove(id(value))


def _write(value: object, depth: int, lines: list[str], active: set[int]) -> None:
    """Add the text to the last line, with one line for each member when it does not fit.

    `pprint` builds the text of a whole value again at each level, which is quadratic for a deep tree.
    """
    text = _flat(value, _WIDTH - min(depth, _WIDTH // 2), active)
    parts = _parts(value)
    if text is not None or parts is None:
        lines[-1] += repr(value) if text is None else text
        return
    opening, closing, members = parts
    active.add(id(value))
    lines[-1] += opening
    for label, member in members:
        lines.append(" " * (depth + 1) + label)
        _write(member, depth + 1, lines, active)
        lines[-1] += ","
    lines.append(" " * depth + closing.lstrip(","))
    active.remove(id(value))
