"""Types, effects, and linking of `std.files.archive`. Coverage program: docs/examples/02-intermediate/33-archives.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.runtime_sources import runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY, ModuleGraphError
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.files.archive as archive\nimport std.files.io as io\nimport std.chrono.time as time\n\n"


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        IMPORTS + "fn use(found: archive.Archive, entry: archive.Entry) -> Result[None, archive.ArchiveError]:\n"
        "    let opened: archive.Archive = try archive.open('a', password='p')\n"
        "    let entries: list[archive.Entry] = opened.entries()\n"
        "    let path: string = entry.path\n"
        "    let size: int64 = entry.size\n"
        "    let modified: time.Timestamp = entry.modified\n"
        "    let kind: archive.EntryKind = entry.kind\n"
        "    let text: string = try found.read_text('a', limit=5)\n"
        "    let data: list[byte] = try found.read_bytes('a', limit=5)\n"
        "    let file: io.File = try found.open_file('a')\n"
        "    try found.extract_to('a', limit=5, max_entries=5, overwrite=true)\n"
        "    let out: archive.ArchiveWriter = try archive.create('a.zip', password='p', level=9)\n"
        "    try out.add('a', name='b')\n"
        "    try out.add_text('a', 'b')\n"
        "    try out.add_bytes('a', [])\n"
        "    return out.close()\n\nfn main() -> None:\n    print(1)\n",
    )


def test_the_functions_block_async_code(tmp_path: Path) -> None:
    for call in ("archive.open('a')", "archive.create('a.zip')"):
        assert "Blocking" in errors(tmp_path, f"{IMPORTS}async fn main() -> None:\n    let _ = {call}\n"), call


def test_the_parts_of_the_module_are_private(tmp_path: Path) -> None:
    source = "from std.files.archive.shared import source_of\n\nfn main() -> None:\n    print(1)\n"
    with pytest.raises(ModuleGraphError, match="unknown standard module 'std.files.archive.shared'"):
        analyze(tmp_path, source)


def test_a_program_with_the_module_links_zlib(tmp_path: Path) -> None:
    graph, analyses = analyze(tmp_path, f"{IMPORTS}fn main() -> None:\n    let _ = archive.open('a')\n")
    found = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    assert (found.gzip, found.files, found.event_loop) == (True, True, False)
