"""Types, purity, and linking of `std.formats.encoding`.

Coverage program: docs/examples/02-intermediate/27-encodings.sl.
"""

from __future__ import annotations

import re
from pathlib import Path

import llvmlite.binding as binding
import pytest

from src.runtime_sources import RuntimeParts, runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.formats.encoding as encoding\nfrom std.formats.encoding import EncodingError\n\n"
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
        "    let bytes: list[byte] = encoding.utf8(text='é')\n"
        "    let lossy: string = encoding.from_utf8_lossy(data=bytes)\n"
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
    assert options == RuntimeParts()


def test_utf8_lowers_to_the_runtime_of_strings(tmp_path: Path) -> None:
    source = f"{IMPORTS}fn main() -> None:\n    print(encoding.from_utf8_lossy(encoding.utf8('a')))\n"
    graph, analyses = analyze(tmp_path, source)
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyses))
    llvm_module.verify()
    entry = str(llvm_module.get_function("main"))
    assert "call ptr @sigil_string_decode_utf8(ptr " in entry
    # A native that returns a list also gets the descriptor of its elements.
    assert re.search(
        r"(%\S+) = bitcast \S+ @\.sigil\.typeops\.byte\S* to ptr\n.*@sigil_string_encode_utf8\(.*, ptr \1\)", entry
    )


def test_only_a_list_of_bytes_is_accepted(tmp_path: Path) -> None:
    for name in ("from_utf8_lossy", "from_utf8", "hex", "base64"):
        assert "list[byte]" in errors(tmp_path, f"{IMPORTS}fn main() -> None:\n    print(encoding.{name}([1, 2]))\n")
