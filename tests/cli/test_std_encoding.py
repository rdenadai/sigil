"""Types, purity, and linking of `std.encoding`.

Coverage program: docs/examples/02-intermediate/27-encodings.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.main import runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.encoding as encoding\nfrom std.encoding import EncodingError\n\n"
MAIN = "\nfn main() -> None:\n    print(1)\n"


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        f"{IMPORTS}pure fn every(data: list[byte]) -> Result[list[byte], EncodingError]:\n"
        "    let one: string = encoding.hex(data=data)\n"
        "    let two: string = encoding.base64(data=data)\n"
        "    let three: string = encoding.base64_url(data=data)\n"
        "    let first: list[byte] = try encoding.from_hex(text=one)\n"
        "    let second: list[byte] = try encoding.from_base64(text=two)\n"
        "    let third: Result[list[byte], EncodingError] = encoding.from_base64_url(text=three)\n"
        "    let text: Result[string, EncodingError] = encoding.from_utf8(data=first)\n"
        "    return third\n\n"
        "fn place(error: EncodingError) -> int64:\n    let message: string = error.message\n"
        f"    return error.position\n{MAIN}",
    )


def test_main_can_return_the_error(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        f"{IMPORTS}fn main() -> Result[None, Error]:\n    print(try encoding.from_hex('00'))\n    return Ok(None)\n",
    )


@pytest.mark.parametrize("name", ["hex_bytes", "base64_text", "base64_bytes", "utf8_text"])
def test_the_natives_that_the_module_uses_are_private(tmp_path: Path, name: str) -> None:
    assert f"'{name}'" in errors(tmp_path, f"{IMPORTS}fn main() -> None:\n    encoding.{name}\n")


def test_std_encoding_links_nothing_more(tmp_path: Path) -> None:
    graph, analyses = analyze(tmp_path, f"{IMPORTS}fn main() -> None:\n    print(encoding.hex([byte(1)]))\n")
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    assert not any(options.values())
