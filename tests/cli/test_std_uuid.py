"""Types, purity, and linking of `std.formats.uuid`.

Coverage program: docs/examples/02-intermediate/32-uuids.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts, runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.formats.uuid as uuid\nfrom std.formats.uuid import Uuid, UuidError\n\n"


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        f"{IMPORTS}pure fn known(text: string) -> Result[Uuid, UuidError]:\n"
        "    let namespaces: list[Uuid] = [uuid.DNS, uuid.URL, uuid.OID, uuid.X500, uuid.NIL, uuid.MAX]\n"
        "    let named: Uuid = uuid.v5(namespace=namespaces.get(0), name=text)\n"
        "    let older: Uuid = uuid.v3(namespace=named, name=text)\n"
        "    let number: int32 = uuid.version(id=older)\n"
        "    let data: list[byte] = uuid.to_bytes(id=named)\n"
        "    let back: Result[Uuid, UuidError] = uuid.from_bytes(data=data)\n"
        "    return uuid.parse(text=text)\n\n"
        "fn main() -> Result[None, Error]:\n"
        "    let first: Uuid = uuid.v4()\n    let second: Uuid = uuid.v7()\n    let text: string = first\n"
        "    let wrong: Uuid = try Uuid.from(text)\n"
        "    print(try known(second))\n    return Ok(None)\n",
    )


@pytest.mark.parametrize("name", ["v4", "v7"])
def test_a_random_one_is_not_pure(tmp_path: Path, name: str) -> None:
    source = f"{IMPORTS}pure fn next() -> Uuid:\n    return uuid.{name}()\n\nfn main() -> None:\n    print(next())\n"
    assert f"'next' is declared pure but calls '{name}'" in errors(tmp_path, source)


def test_a_plain_string_is_no_uuid(tmp_path: Path) -> None:
    source = f"{IMPORTS}fn show(id: Uuid) -> None:\n    print(id)\n\nfn use(text: string) -> None:\n    show(text)\n"
    assert "Uuid" in errors(tmp_path, f"{source}\nfn main() -> None:\n    use('a')\n")


@pytest.mark.parametrize("name", ["random_bits", "sha1", "md5", "is_uuid", "last_time"])
def test_the_parts_that_the_module_uses_are_private(tmp_path: Path, name: str) -> None:
    assert f"'{name}'" in errors(tmp_path, f"{IMPORTS}fn main() -> None:\n    uuid.{name}\n")


def test_std_uuid_links_only_what_asks_the_system(tmp_path: Path) -> None:
    graph, analyses = analyze(tmp_path, f"{IMPORTS}fn main() -> None:\n    print(uuid.v7())\n")
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    assert options == RuntimeParts(environment=True)
