"""Types, effects, and linking of `std.files.gzip`. Coverage program: docs/examples/02-intermediate/31-gzip.sl."""

from __future__ import annotations

import subprocess
from pathlib import Path

from src.runtime_sources import GZIP_SOURCES, RuntimeParts, runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.files.gzip as gzip\nimport std.files.io as io\nfrom std.files.gzip import GzipError\n\n"


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        IMPORTS + "fn use(data: list[byte]) -> Result[None, Error]:\n"
        "    let small: list[byte] = gzip.compress(data, level=9)\n"
        "    let same: Result[list[byte], GzipError] = gzip.decompress(data, limit=5)\n"
        "    let source: Result[io.File, io.IoError] = gzip.open('a')\n"
        "    let target: Result[io.File, io.IoError] = gzip.create('a', level=1)\n"
        "    let packed: list[byte] = gzip.Compressor(level=1).add(data)\n"
        "    let rest: list[byte] = gzip.Compressor().finish()\n"
        "    let plain: Result[list[byte], GzipError] = gzip.Decompressor(limit=9).add(data)\n"
        "    let ended: Result[None, GzipError] = gzip.Decompressor().finish()\n"
        "    return Ok(None)\n\nfn main() -> None:\n    print(1)\n",
    )


def test_only_the_files_block_async_code(tmp_path: Path) -> None:
    source = f"{IMPORTS}async fn main() -> None:\n    print(gzip.decompress(gzip.compress([])))\n"
    analyze(tmp_path, source)
    assert "Blocking" in errors(tmp_path, source.replace("gzip.decompress(gzip.compress([]))", "gzip.open('a')"))


def test_only_a_program_with_the_module_links_zlib(tmp_path: Path) -> None:
    def options(source: str) -> RuntimeParts:
        graph, analyses = analyze(tmp_path, source)
        return runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))

    found = options(f"{IMPORTS}fn main() -> None:\n    print(gzip.compress([]))\n")
    # The runtime adds the natives of files that those of gzip call.
    assert (found.gzip, found.files, found.event_loop) == (True, False, False)
    assert not options("import std.files.fs as fs\n\nfn main() -> None:\n    print(fs.exists('x'))\n").gzip


def test_a_build_without_zlib_says_what_to_install() -> None:
    source = Path("src/runtime") / GZIP_SOURCES[0]
    built = subprocess.run(
        ["cc", "-D__has_include(x)=0", "-Wno-builtin-macro-redefined", "-fsyntax-only", str(source)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert built.returncode != 0
    assert "std.files.gzip and std.files.archive need the zlib library: install zlib1g-dev" in built.stderr
