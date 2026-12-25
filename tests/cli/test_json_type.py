"""The type `Json` of `std.formats.json` in the analysis: what becomes one, what does not, and its name in messages.

Coverage program: docs/examples/02-intermediate/28-json-values.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.analyzer.types import JSON, STRING, CollectionType, MapType, OptionType, UnionType, is_json, substitute_type
from src.analyzer.types.base import BOOL, FLOAT64, INT64
from src.analyzer.type_parts import component_types
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.formats.json as json\nfrom std.formats.json import Json\n\n"


def program(*lines: str) -> str:
    return IMPORTS + "fn main() -> None:\n" + "".join(f"    {line}\n" for line in lines)


def test_the_type_is_its_union_one_level_at_a_time() -> None:
    members = (BOOL, INT64, FLOAT64, STRING, CollectionType("list", JSON), MapType(STRING, JSON))
    written = OptionType(UnionType(members))
    assert written == JSON and is_json(written)
    assert not is_json(OptionType(UnionType(members[:-1])))
    assert substitute_type(CollectionType("list", JSON), {}).element is JSON
    assert set(component_types(MapType(STRING, JSON))) == {MapType(STRING, JSON), STRING, JSON}


@pytest.mark.parametrize(
    "line",
    (
        "let whole: json.Json = {'a': [1, 2.5, 'b', true, None, {}, []]}",
        "let field: map[string, Json] = {'a': {'b': {'c': None}}}",
        "let items: list[Json] = ['a', 1, {'b': [[]]}]",
        "let small: int32 = 1\n    let number: Json = small",
        "let ages: map[string, int64] = {'Ana': 41}\n    let people: Json = ages",
        "let names: list[string] = ['Ana']\n    let people: map[string, Json] = {'names': names}",
        "let few: Union[int64, string] = 1\n    let more: Json = few",
        "let maybe: Option[string] = None\n    let more: Json = maybe",
        "let full: Option[Union[bool, int64, float64, string, list[Json], map[string, Json]]] = 1\n"
        "    let same: Json = full\n    let again: map[string, Json] = {'a': full}",
    ),
)
def test_values_that_become_json(tmp_path: Path, line: str) -> None:
    analyze(tmp_path, program(line))


@pytest.mark.parametrize(
    ("line", "message"),
    (
        ("let made: Json = {'a': {1: 2}}", "Cannot assign map[string, map[int32, int32]] to Json"),
        ("let made: Json = (1, 2)", "Cannot assign tuple[int32, int32] to Json"),
        ("let made: Json = 1\n    print(made + 1)", "Cannot perform operation '+' between Json and int32"),
        ("let made: Json = 1\n    print(made is int32)", "int32 is not a member of Json"),
        (
            "let made: Json = 1\n    print(match made:\n        None => 1\n        i: int64 => 2)",
            "every member of Json",
        ),
        ("let made: map[Json, int32] = {}", "Map key type 'list[Json]' is not hashable"),
        (
            "let made: map[string, Json] = {}\n    let back: map[string, int64] = made",
            "map[string, Json] to map[string",
        ),
        ("let made = Json(1)", "Json is a type, not a value"),
        ("let made: Json[int32] = 1", "'Json' is not a generic type"),
    ),
)
def test_errors_say_the_name_and_not_the_union(tmp_path: Path, line: str, message: str) -> None:
    found = errors(tmp_path, program(line))
    assert message in found
    assert "sigil_module" not in found


def test_a_program_cannot_declare_such_a_name(tmp_path: Path) -> None:
    assert "The type 'Tree' has no end" in errors(tmp_path, "type Tree = Union[int32, list[Tree]]\n")


@pytest.mark.parametrize(
    "line",
    (
        "let made: map[string, Json] = {}\n    let found: Json = made.get('a')",
        "let made: map[string, Json] = {}\n    let found: Json = made.get(key='a')",
        "let made: map[int32, Option[string]] = {}\n    let found: Option[string] = made.get(1)",
    ),
)
def test_a_map_of_options_needs_no_fallback(tmp_path: Path, line: str) -> None:
    analyze(tmp_path, program(line))


@pytest.mark.parametrize(
    ("line", "message"),
    (
        (
            "let made: map[string, int32] = {}\n    let found: int32 = made.get('a')",
            "Cannot assign Option[int32] to int32",
        ),
        ("let made: map[string, Json] = {}\n    print(made.get(fallback=1))", "Missing required argument 'key'"),
        ("let made: map[string, Json] = {}\n    print(made.get(1))", "Argument 1 expects string, got int32"),
        ("let made: map[string, Json] = {}\n    print(made.get('a', 1, 2))", "'get' expects 2 arguments, got 3"),
    ),
)
def test_other_calls_of_get_are_errors(tmp_path: Path, line: str, message: str) -> None:
    assert message in errors(tmp_path, program(line))
