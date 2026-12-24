"""The values of a counterexample as Sigil writes them."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from src.analyzer.symbols import source_names
from src.analyzer.types import BOOL, BYTE, NONE, STRING, EnumType, SemanticType, TupleType
from src.verification.program import Cases, is_product
from src.verification.script import (
    WIDTHS,
    Changed,
    Chosen,
    Hidden,
    Items,
    Joined,
    Seq,
    Sum,
    Term,
    Unknown,
    Value,
)

# A longer list only shows its length.
_MOST_SHOWN = 8
_ESCAPES = {"\\": "\\\\", "'": "\\'", "\n": "\\n", "\r": "\\r", "\t": "\\t", "\0": "\\0"}


def number_of(value: int, kind: SemanticType) -> int:
    """The number that these bits mean."""
    width = WIDTHS.get(kind, 0)
    return value - 2**width if kind not in {BOOL, BYTE} and value >= 2 ** (width - 1) else value


def leaves(value: Term) -> list[Value]:
    """The parts of a value that the solver knows."""
    if isinstance(value, Sum):
        return [value.tag, *(leaf for fields in value.fields for part in fields or () for leaf in leaves(part))]
    if not isinstance(value, Seq):
        return [value] if isinstance(value, Value) else []
    found, pending, seen = [], [value], set()
    while pending:
        item = pending.pop()
        found.append(item.length)
        shape = item.shape
        if id(shape) in seen:
            continue
        seen.add(id(shape))
        if isinstance(shape, Unknown):
            found += [leaf for index, element in shape.reads for leaf in (index, *leaves(element))]
        elif isinstance(shape, Items):
            found += [leaf for element in shape.items for leaf in leaves(element)]
        elif isinstance(shape, Changed):
            found += [shape.index, *leaves(shape.value)]
            pending.append(shape.base)
        else:
            if isinstance(shape, Chosen):
                found.append(Value(BOOL, shape.condition))
            pending += [shape.first, shape.second]
    return found


class Shown:
    """Writes values, given the numbers of the solver by their names."""

    def __init__(self, values: dict[str, int], cases: Callable[[SemanticType], Cases], texts: dict[str, int]) -> None:
        self._values = values
        self._cases = cases
        self._texts = {(len(text), number): text for text, number in texts.items()}

    def _number(self, value: Value) -> int | None:
        if value.term.startswith("(_ bv"):
            found: int | None = int(value.term[5:].split()[0])
        elif value.term in {"true", "false"}:
            found = value.term == "true"
        else:
            found = self._values.get(value.term)
        return None if found is None else number_of(found, value.kind)

    def text(self, value: Term) -> str:
        if isinstance(value, Hidden):
            return "None" if value.kind == NONE else "..."
        if isinstance(value, Sum):
            return self._string(value) if value.kind == STRING else self._case(value)
        if isinstance(value, Seq):
            return self._list(value)
        found = self._number(value) if isinstance(value, Value) else None
        if found is None:
            return "?"
        return ("true" if found else "false") if value.kind == BOOL else str(found)

    def _string(self, value: Sum) -> str:
        """The solver knows the text only when it is one of the source."""
        length, identity = (self._number(part) for part in value.fields[0] or () if isinstance(part, Value))
        if length is None or identity is None:
            return "?"
        known = self._texts.get((length, identity))
        if known is None:
            return f"'...' with {length} character{'' if length == 1 else 's'}"
        return "'" + "".join(_ESCAPES.get(character, character) for character in known) + "'"

    def _case(self, value: Sum) -> str:
        """The solver knows the case as a number."""
        tag = self._number(value.tag)
        if tag is None:
            return "?"
        name, fields = self._cases(value.kind)[tag]
        parts = [self.text(part) for part in value.fields[tag] or ()]
        if isinstance(value.kind, TupleType):
            return f"({', '.join(parts)}{',' if len(parts) == 1 else ''})"
        if isinstance(value.kind, EnumType) or is_product(value.kind):
            name = source_names(str(value.kind)) + (f".{name}" if name else "")
            named = ", ".join(f"{field}: {part}" for field, part in zip(fields, parts, strict=True))
            return f"{name} {{ {named} }}" if named else name
        return f"{name}({parts[0]})" if name and parts else name or parts[0]

    def _list(self, value: Seq) -> str:
        length = self._number(value.length)
        if length is None:
            return "?"
        shown = [self._element(value, place) for place in range(min(length, _MOST_SHOWN))]
        if length <= _MOST_SHOWN:
            return f"[{', '.join(shown)}]"
        while shown and shown[-1] == "_":
            shown.pop()
        return f"[{', '.join([*shown, '...'])}] with {length} elements"

    def _element(self, value: Seq, place: int) -> str:
        """An element that no part of the proof reads can be any one."""
        shape: Any = value.shape
        while not isinstance(shape, Items | Unknown):
            if isinstance(shape, Changed):
                if self._number(shape.index) == place:
                    return self.text(shape.value)
                shape = shape.base.shape
            elif isinstance(shape, Chosen):
                shape = (shape.first if self._number(Value(BOOL, shape.condition)) else shape.second).shape
            else:
                assert isinstance(shape, Joined)
                start = self._number(shape.first.length) or 0
                place, shape = (place, shape.first.shape) if place < start else (place - start, shape.second.shape)
        if isinstance(shape, Items):
            return self.text(shape.items[place]) if place < len(shape.items) else "?"
        return next((self.text(element) for index, element in shape.reads if self._number(index) == place), "_")


__all__ = ["Shown", "leaves", "number_of"]
