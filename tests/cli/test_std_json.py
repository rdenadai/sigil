"""Types, purity, and linking of the functions of `std.json`.

Coverage program: docs/examples/02-intermediate/28b-json-documents.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.main import runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.json as json\nfrom std.json import Json, JsonError\n\n"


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
        ("json.dump((1, 2))", "expects Json"),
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
    # std.io, for the UTF-8 of a text, brings the C code of files, and no library.
    assert {name for name, value in options.items() if value} == {"files"}
