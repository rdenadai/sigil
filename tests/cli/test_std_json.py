"""Types, purity, and linking of the functions of `std.formats.json`.

Coverage program: docs/examples/02-intermediate/28b-json-documents.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts, runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.formats.json as json\nfrom std.formats.json import Json, JsonError\n\n"


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        f"{IMPORTS}pure fn all_of(text: string) -> Result[string, JsonError]:\n"
        "    let fields: map[string, Json] = try json.parse(text)\n"
        "    let value: Json = try json.parse_value(text=text)\n"
        "    let plain: string = try json.dump(value)\n"
        "    return json.dump(fields, indent=2)\n\n"
        "fn main() -> None:\n    match all_of('1'):\n        Err(error) => print(error.line + error.column)\n"
        "        Ok(text) => print(text)\n",
    )


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("json.parse(1)", "expects string"),
        ("json.dump((1, 2))", "does not conform to protocol 'ToJson'"),
        ("json.dump(1, '  ')", "expects int32"),
        ("json.dump(1, -1)", "requires indent >= 0"),
        ("json.quoted('a')", "quoted"),
        ("json.Reader([])", "Reader"),
    ],
)
def test_wrong_calls_are_errors(tmp_path: Path, line: str, message: str) -> None:
    assert message in errors(tmp_path, f"{IMPORTS}fn main() -> None:\n    let value = {line}\n")


def test_std_json_links_no_other_library(tmp_path: Path) -> None:
    graph, analyses = analyze(tmp_path, f"{IMPORTS}fn main() -> None:\n    print(json.dump([1]))\n")
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    assert options == RuntimeParts()


@pytest.mark.parametrize(
    ("name", "module"),
    [
        ("FromJson", "formats.json"),
        ("ToJson", "formats.json"),
        ("FromRow", "data.sqlite"),
        ("Settings", "system.settings"),
    ],
)
@pytest.mark.parametrize("field", ["Shape", "Option[Shape]"])
def test_an_enum_is_a_field_only_when_it_is_a_name(tmp_path: Path, name: str, module: str, field: str) -> None:
    source = (
        f"from std.{module} import {name}\n\n@derive({name})\nrecord Drawing:\n    shape: {field}\n\n"
        "enum Shape:\n    Empty\n    Circle { radius: int32 }\n\nfn main() -> None:\n    print(1)\n"
    )
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source)
    [error] = caught.value.exceptions
    assert error.note == "The variant 'Circle' of 'Shape' has fields, and only its name would be written"
    analyze(tmp_path, source.replace("    Circle { radius: int32 }", "    Circle"))
