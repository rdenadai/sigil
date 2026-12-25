"""Types, effects, and linking of `std.files.digest`. Coverage program: docs/examples/02-intermediate/36-digests.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from src.runtime_sources import RuntimeParts, runtime_link_options
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.files.digest as digest\nimport std.files.io as io\n\n"


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        IMPORTS + "fn use(data: list[byte]) -> Result[None, Error]:\n"
        "    let short: list[byte] = digest.sha256(data)\n"
        "    let long: list[byte] = digest.sha512('text')\n"
        "    let file: Result[list[byte], io.IoError] = digest.sha256_file('a')\n"
        "    let long_file: Result[list[byte], io.IoError] = digest.sha512_file('a')\n"
        "    let mark: list[byte] = digest.hmac_sha256('key', data)\n"
        "    let equal: bool = digest.same(mark, 'text')\n"
        "    let sum: int64 = digest.crc32(data)\n"
        "    let old: list[list[byte]] = [digest.old_sha1(data), digest.old_md5('')]\n"
        "    let stored: string = digest.hash_password('p')\n"
        "    let right: bool = digest.check_password('p', stored)\n"
        "    let pieces = digest.Sha256()\n"
        "    pieces.add(data)\n"
        "    pieces.add('text')\n"
        "    let all_of: list[byte] = pieces.finish()\n"
        "    let other: list[byte] = digest.Sha512().finish()\n"
        "    return Ok(None)\n\n"
        "pure fn mixed(data: string) -> int64:\n"
        "    return digest.crc32(digest.hmac_sha256(digest.sha512(data), digest.old_md5(data)))\n\n"
        "fn main() -> None:\n    print(1)\n",
    )


@pytest.mark.parametrize("call", ["hash_password('p')", "check_password('p', '')", "sha256_file('p')"])
def test_what_takes_long_blocks_async_code(tmp_path: Path, call: str) -> None:
    source = f"{IMPORTS}async fn main() -> None:\n    print(digest.sha256('p'))\n"
    analyze(tmp_path, source)
    assert "Blocking" in errors(tmp_path, source.replace("sha256('p')", call))


@pytest.mark.parametrize(
    ("call", "digests", "passwords"),
    [("sha256('p')", True, False), ("crc32('p')", True, False), ("hash_password('p')", False, True)],
)
def test_only_a_program_with_passwords_links_openssl(tmp_path: Path, call: str, digests: bool, passwords: bool) -> None:
    graph, analyses = analyze(tmp_path, f"{IMPORTS}fn main() -> None:\n    print(digest.{call})\n")
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    assert options == RuntimeParts(digests=digests, passwords=passwords, files=options.files)
