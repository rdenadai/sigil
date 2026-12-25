"""Types, purity, and linking of the functions of `std.formats.toml`.

Coverage program: docs/examples/02-intermediate/28d-toml-documents.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts, runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors

IMPORTS = (
    "import std.formats.toml as toml\nfrom std.formats.json import FromJson, Json, ToJson\nfrom std.formats.toml import TomlError\n\n"
    "@derive(FromJson, ToJson)\nrecord Server:\n    port: int32\n\n"
)


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        f"{IMPORTS}pure fn all_of(text: string) -> Result[string, TomlError]:\n"
        "    let fields: map[string, Json] = try toml.parse(text=text)\n"
        "    let server: Server = try toml.parse_as[Server](text)\n"
        "    let plain: string = try toml.dump(server)\n"
        "    let written: string = try toml.dump({'a': None, 'b': [1, 'x']})\n"
        "    return toml.dump(fields)\n\n"
        "fn main() -> None:\n    match all_of('1'):\n        Err(error) => print(error.line + error.column)\n"
        "        Ok(text) => print(text)\n",
    )


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("toml.parse(1)", "expects string"),
        ("toml.dump((1, 2))", "does not conform to protocol 'ToJson'"),
        ("toml.dump({'a': 1}, 2)", "expects"),
        ("toml.Reader('')", "Reader"),
        ("toml.quoted('a')", "quoted"),
    ],
)
def test_wrong_calls_are_errors(tmp_path: Path, line: str, message: str) -> None:
    assert message in errors(tmp_path, f"{IMPORTS}fn main() -> None:\n    let value = {line}\n")


def test_std_toml_links_no_other_library(tmp_path: Path) -> None:
    graph, analyses = analyze(tmp_path, f"{IMPORTS}fn main() -> None:\n    print(toml.parse('a = 1'))\n")
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    assert options == RuntimeParts()
