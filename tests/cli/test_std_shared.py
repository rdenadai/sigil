"""Imports, types, lowering and linking of `std.shared`.

Coverage program: docs/examples/04-expert/21e-shared-memory.sl.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
from llvmlite import binding

from src import main as main_module
from src.cli.toolchain import LinkOptions
from src.main import runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.shared as shared\nfrom std.shared import SharedBuffer, SharedError, SharedReason\n\n"
SYNC = "fn main() -> None:\n    print(1)\n"
USES = (
    "let made: Result[SharedBuffer, SharedError] = shared.create(name='a', size=8)",
    "let opened: Result[SharedBuffer, SharedError] = shared.open(name='a')",
    "let gone: Result[None, SharedError] = shared.unlink(name='a')",
    "let plain: Result[SharedBuffer, SharedError] = shared.allocate(size=8)",
    "let size: int64 = shared.size(buffer=b)",
    "let small: byte = shared.get_u8(buffer=b, offset=0)",
    "shared.set_u8(b, 0, value=small)",
    "let word: int32 = shared.get_i32(b, 0)",
    "shared.set_i32(b, 0, value=word)",
    "let wide: int64 = shared.get_i64(b, 0)",
    "shared.set_i64(b, 0, value=wide)",
    "let real: float64 = shared.get_f64(b, 0)",
    "shared.set_f64(b, 0, value=real)",
    "let data: list[byte] = shared.read_bytes(b, offset=0, count=8)",
    "shared.write_bytes(b, offset=0, data=data)",
    "let loaded: int32 = shared.atomic_load_i32(b, 0)",
    "let loaded_wide: int64 = shared.atomic_load_i64(b, 0)",
    "shared.atomic_store_i32(b, 0, value=loaded)",
    "shared.atomic_store_i64(b, 0, value=loaded_wide)",
    "let added: int32 = shared.atomic_add_i32(b, 0, delta=1)",
    "let added_wide: int64 = shared.atomic_add_i64(b, 0, delta=1)",
    "let found: int32 = shared.compare_exchange_i32(b, 0, expected=0, desired=1)",
    "let found_wide: int64 = shared.compare_exchange_i64(b, 0, expected=0, desired=1)",
)


def using(*lines: str, keyword: str = "fn") -> str:
    """Return a program with the lines in a function that has a buffer."""
    body = "".join(f"    {line}\n" for line in lines)
    return f"{IMPORTS}{keyword} use(b: SharedBuffer) -> None:\n{body}\n{SYNC}"


@pytest.mark.parametrize("keyword", ["fn", "async fn"])
def test_every_export_has_its_documented_type_and_never_blocks(tmp_path: Path, keyword: str) -> None:
    analyze(tmp_path, using(*USES, keyword=keyword))


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("let made = SharedBuffer()", "SharedBuffer is an opaque type: it cannot be constructed or used as a value"),
        ("print(b == b)", "SharedBuffer values have no =="),
        ("print(b)", "print does not support argument type 'SharedBuffer'"),
        ("let seen = {b}", "Set element type 'SharedBuffer' is not hashable"),
    ],
)
def test_a_buffer_is_an_opaque_handle(tmp_path: Path, statement: str, message: str) -> None:
    assert message in errors(tmp_path, using(statement))


@pytest.mark.parametrize("name", ["sigil_shared_create", "close"])
def test_names_that_std_shared_does_not_export_are_unknown(tmp_path: Path, name: str) -> None:
    assert f"Unknown symbol '{name}' in module 'std.shared'" in errors(
        tmp_path, f"from std.shared import {name}\n\n{SYNC}"
    )


MAIN = "fn main() -> Result[None, {error}]:\n    return Err({error} {{ reason: {reason}, message: 'm' }})\n"


@pytest.mark.parametrize("prefix", ["", "async "])
def test_main_reports_the_error_record_of_std_shared(tmp_path: Path, prefix: str) -> None:
    graph, analyses = analyze(
        tmp_path, IMPORTS + prefix + MAIN.format(error="SharedError", reason="SharedReason.NotFound")
    )
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyses), context=binding.create_context())
    llvm_module.verify()
    assert "call void @sigil_std_error_report(" in str(llvm_module.get_function("main"))
    assert 'c"shared\\00"' in str(llvm_module)


def test_a_local_record_named_shared_error_is_not_the_std_one(tmp_path: Path) -> None:
    local = "record SharedError:\n    reason: string\n    message: string\n\n"
    assert "main must return" in errors(tmp_path, local + MAIN.format(error="SharedError", reason="'r'"))


def test_views_are_direct_calls_and_link_no_event_loop(tmp_path: Path) -> None:
    graph, analyses = analyze(tmp_path, using(*USES))
    ir_text = compile_module_graph(graph, analyses)
    binding.parse_assembly(ir_text, context=binding.create_context()).verify()
    assert re.search(r'call i64 @"?sigil_shared_get_i64"?\(ptr \S+, i64 0\)', ir_text)
    assert re.search(r'call void @"?sigil_shared_set_f64"?\(ptr \S+, i64 0, double \S+\)', ir_text)
    assert re.search(r'call i32 @"?sigil_shared_compare_exchange_i32"?\(ptr \S+, i64 0, i32 0, i32 1\)', ir_text)
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, ir_text)
    assert options["shared_memory"]
    assert not options["event_loop"] and not options["async_runtime"]


def test_only_programs_that_import_std_shared_link_it(tmp_path: Path) -> None:
    graph, analyses = analyze(tmp_path, "import std.process as process\n\n" + SYNC)
    assert not runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))["shared_memory"]


def test_linux_programs_also_link_librt(monkeypatch: pytest.MonkeyPatch) -> None:
    flags = {
        "async_runtime": False,
        "event_loop": False,
        "tls": False,
        "files": False,
        "environment": False,
        "matrices": False,
        "patterns": False,
        "properties": False,
        "generators": False,
        "workers": False,
        "gzip": False,
        "sqlite": False,
        "optimize": False,
    }
    for platform, libraries in (("linux", ("rt",)), ("darwin", ())):
        monkeypatch.setattr(sys, "platform", platform)
        inputs, _, options = main_module._runtime_sources("cc", **flags, shared_memory=True)
        assert options == LinkOptions(libraries)
        assert {"shared.c", "files.c"} <= {Path(source).name for source in inputs}
