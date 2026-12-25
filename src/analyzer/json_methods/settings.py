"""Writes the function that makes a record from the settings of std.settings, as source of the module of the record."""

from __future__ import annotations

from typing import Any

from src.analyzer.static_values import has_declared_default
from src.analyzer.types import STRING, EnumType, OptionType, RecordType, ResultType, SemanticType
from src.lexer.token import Token
from src.parser.schema import ASTNode

from src.analyzer.json_methods.functions import (
    JSON_SCALARS,
    SECRET,
    SETTINGS,
    SETTINGS_ERROR,
    SETTINGS_GIVEN,
    has_names,
    part_of,
)
from src.analyzer.json_methods.records import RecordWriter

_ERROR = RecordType(SETTINGS_ERROR)


def _is_text(kind: SemanticType) -> bool:
    return has_names(kind) or (kind.wide or kind) in {*JSON_SCALARS, SECRET}


def has_text(kind: SemanticType) -> bool:
    """Tell whether the text of a setting can become a field of this type."""
    kind = kind.inner if isinstance(kind, OptionType) else kind
    part = part_of(kind)
    return _is_text(kind) or (part is not None and part[0] == "list" and _is_text(part[1]))


class SettingsWriter(RecordWriter):
    module = SETTINGS
    method = "from_settings"

    def from_settings(self, token: Token) -> list[ASTNode]:
        if not all(map(has_text, self._kinds)):
            return []  # The analysis of the record reports the field.
        self._readers = []
        lines, taken = [], []
        given: dict[str, Any] = {}
        for index, (field, kind) in enumerate(zip(self._fields(), self._kinds, strict=True)):
            inner = kind.inner if isinstance(kind, OptionType) else kind
            function = "read_field" if inner is kind else "read_option"
            read = f"{function}(typepart{index}, value, text{index}, {self._text_reader(inner, token)})"
            if has_declared_default(field):
                read = f"has(value, text{index}) ? {read} : Ok(default{index})"
                given[f"default{index}"] = field.children[0]
            # Every field is read before the first error returns, which has all of them.
            lines.append(f"    let found{index}_: result{index} = {read}")
            taken.append(f"    let field{index}_: type{index} = try found{index}_")
            given |= {
                f"type{index}": kind,
                f"typepart{index}": inner,
                f"result{index}": ResultType(kind, _ERROR),
                f"text{index}": field.value.name.upper(),
            }
        lines += ["    try done(value)", *taken, *self._made(given)]
        returns = ResultType(self._kind(), _ERROR)
        return [*self._readers, self._function("from_settings", SETTINGS_GIVEN, returns, lines, given, token)]

    def _text_reader(self, kind: SemanticType, token: Token) -> str:
        """Write the function that reads a type from a text, and return the name for it in the source."""
        given: dict[str, Any] = {}
        if kind.wide is not None:
            given["convert"] = kind.symbol  # type: ignore[attr-defined]
            body = f"checked(convert(try {self._text_reader(kind.wide, token)}(value)))"
        elif (part := part_of(kind)) is not None:
            given["type0"] = part[1]
            body = f"read_items(type0, value, {self._text_reader(part[1], token)})"
        elif isinstance(kind, EnumType):
            given["type0"] = kind
            body = "enum_of(type0, value)"
        else:
            body = "secret_of(value)" if kind == SECRET else f"{kind}_of(value)"
        name = f"reader{len(self._readers)}_"
        returns = ResultType(kind, STRING)
        self._readers.append(
            self._function(f"from_settings{name}", STRING, returns, [f"    return {body}"], given, token)
        )
        return name
