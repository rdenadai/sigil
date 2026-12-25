"""Writes the function that turns a row of std.data.sqlite into a record, as source of the module of the record."""

from __future__ import annotations

from typing import Any

from src.analyzer.static_values import has_declared_default
from src.analyzer.standard import DATABASE_ROW, DATABASE_VALUE
from src.analyzer.types import BYTE, STRING, CollectionType, EnumType, OptionType, RecordType, ResultType, SemanticType
from src.lexer.token import Token
from src.parser.schema import ASTNode

from src.analyzer.json_methods.functions import JSON_SCALARS, SQLITE, SQLITE_ERROR, has_names
from src.analyzer.json_methods.records import RecordWriter

_BYTES = CollectionType("list", BYTE)


def has_column(kind: SemanticType) -> bool:
    """Tell whether a value of SQLite can become a field of this type."""
    kind = kind.inner if isinstance(kind, OptionType) else kind
    return has_names(kind) or (kind.wide or kind) in {*JSON_SCALARS, _BYTES}


class RowWriter(RecordWriter):
    module = SQLITE
    method = "from_row"

    def from_row(self, token: Token) -> list[ASTNode]:
        if not all(map(has_column, self._kinds)):
            return []  # The analysis of the record reports the field.
        self._readers = []
        lines: list[str] = []
        given: dict[str, Any] = {}
        for index, (field, kind) in enumerate(zip(self._fields(), self._kinds, strict=True)):
            read = f"try field(text{index}, {self._read(kind, token)}(try column(value, text{index})))"
            if has_declared_default(field):
                read = f"text{index} in value ? {read} : default{index}"
                given[f"default{index}"] = field.children[0]
            lines.append(f"    let field{index}_: type{index} = {read}")
            given |= {f"type{index}": self._open_type(field, kind, token), f"text{index}": field.value.name}
        lines += self._made(given)
        returns = ResultType(self._kind(), RecordType(SQLITE_ERROR))
        return [*self._readers, self._function("from_row", DATABASE_ROW, returns, lines, given, token)]

    def _read(self, kind: SemanticType, token: Token) -> str:
        """Return the name for the function that reads a type, after writing it when std.data.sqlite has none."""
        if kind.wide is None and not isinstance(kind, OptionType | EnumType):
            return "bytes_of" if kind == _BYTES else f"{kind}_of"
        inside: dict[str, Any] = {}
        if isinstance(kind, EnumType):
            inside["type0"] = kind
            lines = ["    return enum_of(type0, value)"]
        elif kind.wide is not None:
            inside["convert"] = kind.symbol  # type: ignore[attr-defined]
            lines = [f"    return checked(convert(try {self._read(kind.wide, token)}(value)))"]
        else:
            read = self._read(kind.inner, token)  # type: ignore[attr-defined]
            lines = ["    if value is None:", "        return Ok(None)", f"    return Ok(try {read}(value))"]
        name = f"reader{len(self._readers)}_"
        returns = ResultType(kind, STRING)
        made = self._function(f"from_row{name}", DATABASE_VALUE, returns, lines, inside, token)
        self._readers.append(made)
        return name
