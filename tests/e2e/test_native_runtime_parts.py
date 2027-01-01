"""Each native of the standard library links in a program that calls nothing else.

A program has only the parts of the C runtime that its natives need, as `docs/examples/02-intermediate/31-gzip.sl`.
"""

from __future__ import annotations

import subprocess
from functools import cache
from pathlib import Path

import pytest

from src.analyzer.standard import _NATIVE_FUNCTIONS, standard_functions
from src.cli.toolchain import libuv_flags, openssl_flags, sqlite_flags
from src.runtime_sources import runtime_link_options


# The compiler writes the code of these.
COMPILED = {"sigil_can_heapify", "sigil_value_clone", "sigil_enum_variant_at"}


@cache
def _symbols(source: str, folder: Path) -> tuple[frozenset[str], frozenset[str]]:
    """What a C file defines, and what it needs from another one."""
    compiled = folder / f"{source.replace('/', '_')}.o"
    flags = [*libuv_flags("cc")[0], *sqlite_flags("cc")[0], *openssl_flags()[0], "-pthread"]
    subprocess.run(["cc", *flags, "-c", source, "-o", str(compiled)], check=True, timeout=300)
    listing = subprocess.run(["nm", str(compiled)], capture_output=True, text=True, check=True, timeout=60).stdout
    rows = [line.split()[-2:] for line in listing.splitlines()]
    return frozenset(name for kind, name in rows if kind != "U"), frozenset(name for kind, name in rows if kind == "U")


def test_a_native_brings_all_that_it_needs(tmp_path_factory: pytest.TempPathFactory) -> None:
    folder = tmp_path_factory.mktemp("parts")
    missing: dict[str, list[str]] = {}
    for module in _NATIVE_FUNCTIONS:
        for native in standard_functions(module):
            symbol = native.native_intrinsic
            if symbol is None or not symbol.startswith("sigil_") or symbol in COMPILED:
                continue
            options = runtime_link_options({"main": {"body": []}}, "main", f"declare void @{symbol}(i8*)\n")
            parts = [_symbols(source, folder) for source in options.sources("cc")[0]]
            defined = frozenset().union(*(part[0] for part in parts))
            needed = frozenset().union(*(part[1] for part in parts)) | {symbol}
            if absent := sorted(name for name in needed - defined if name.startswith("sigil_")):
                missing[f"{module}.{native.name}"] = absent
    assert missing == {}
