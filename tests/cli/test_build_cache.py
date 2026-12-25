"""The cache of object files in the build folder."""

import os
from dataclasses import replace
from pathlib import Path
from threading import Thread

import pytest

from src import build_cache
from src.build_cache import CACHE_FOLDER, BuildCache, CachedBuild, cache_key
from src.runtime_sources import RuntimeParts
from src.lexer import Lexer
from src.module_graph import ModuleGraph, load_module_graph
from src.parser import Parser

BUILD = CachedBuild(b"; ir\n", b"; optimized\n", b"\x7fELF\n\0object", RuntimeParts(files=True))
KEY = "a" * 64


@pytest.fixture(autouse=True)
def _settled_compiler(monkeypatch: pytest.MonkeyPatch) -> None:
    # The compiler's own files may be seconds old in a fresh checkout.
    monkeypatch.setattr(build_cache, "_STARTED", 1 << 62)


@pytest.fixture
def tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "llvm/bin"
    folder.mkdir(parents=True)
    for name in ("llc", "opt"):
        (folder / name).write_text("#!/bin/sh\n")
        (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(folder))
    return folder


def _graph(folder: Path, main: str, **modules: str) -> ModuleGraph:
    folder.mkdir(exist_ok=True)
    for name, source in modules.items():
        (folder / f"{name}.sl").write_text(source)
    entry = folder / "main.sl"
    entry.write_text(main)
    lines = main.splitlines()
    ast = Parser(Lexer("main.sl", lines).tokenize(), lines).parse()
    return load_module_graph(entry, ast, entry_digest=main)


def test_a_build_comes_back_unchanged(tmp_path: Path) -> None:
    cache = BuildCache(tmp_path)
    assert cache.load(KEY) is None
    cache.store(KEY, BUILD)
    assert cache.load(KEY) == BUILD
    assert cache.load("b" * 64) is None


@pytest.mark.parametrize(
    "damage", [lambda data: data[:-1], lambda data: data[:80] + b"?" + data[81:], lambda data: b""]
)
def test_a_damaged_entry_is_a_miss_and_is_replaced(tmp_path: Path, damage) -> None:
    cache = BuildCache(tmp_path)
    cache.store(KEY, BUILD)
    entry = tmp_path / CACHE_FOLDER / KEY
    entry.write_bytes(damage(entry.read_bytes()))
    assert cache.load(KEY) is None
    cache.store(KEY, BUILD)
    assert cache.load(KEY) == BUILD


def test_symlinks_are_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    build = tmp_path / "build"
    build.mkdir()
    (build / CACHE_FOLDER).symlink_to(outside)
    BuildCache(build).store(KEY, BUILD)
    assert not list(outside.iterdir())


def test_the_oldest_entries_go_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = BuildCache(tmp_path)
    cache.store(KEY, BUILD)
    size = (tmp_path / CACHE_FOLDER / KEY).stat().st_size
    monkeypatch.setattr(build_cache, "MAX_CACHE_BYTES", 2 * size)
    for age, key in ((200, KEY), (100, "b" * 64)):
        cache.store(key, BUILD)
        os.utime(tmp_path / CACHE_FOLDER / key, (age, age))
    assert cache.load(KEY) is not None  # Its use makes it the newer one.
    cache.store("c" * 64, BUILD)
    assert {path.name for path in (tmp_path / CACHE_FOLDER).iterdir()} == {KEY, "c" * 64}


def test_an_entry_larger_than_the_cache_is_not_stored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = BuildCache(tmp_path)
    cache.store(KEY, BUILD)
    monkeypatch.setattr(build_cache, "MAX_CACHE_BYTES", 1000)
    cache.store("b" * 64, replace(BUILD, object_file=b"x" * 1000))
    assert cache.load(KEY) == BUILD
    assert [path.name for path in (tmp_path / CACHE_FOLDER).iterdir()] == [KEY]


def test_builds_at_the_same_time_leave_whole_entries(tmp_path: Path) -> None:
    cache = BuildCache(tmp_path)
    seen: list[CachedBuild | None] = []

    def work() -> None:
        for _ in range(30):
            cache.store(KEY, BUILD)
            seen.append(cache.load(KEY))

    threads = [Thread(target=work) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert seen == [BUILD] * 120
    assert [path.name for path in (tmp_path / CACHE_FOLDER).iterdir()] == [KEY]


def test_a_compiler_that_is_being_edited_stores_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_cache, "_STARTED", 0)
    BuildCache(tmp_path).store(KEY, BUILD)
    assert BuildCache(tmp_path).load(KEY) is None


def test_the_key_covers_every_module_and_option(tmp_path: Path, tools: Path) -> None:
    main = "import lib\nprint(lib.value)\n"
    graph = _graph(tmp_path / "app", main, lib="export let value = 1\n")
    key = cache_key(graph, optimize=False)
    assert key is not None and key == cache_key(graph, optimize=False)
    others = [
        cache_key(graph, optimize=True),
        cache_key(graph, optimize=False, test_mode=True),
        cache_key(graph, optimize=False, test_mode=True, sanitize=True),
        cache_key(_graph(tmp_path / "app", main + "\n", lib="export let value = 1\n"), optimize=False),
        cache_key(_graph(tmp_path / "app", main, lib="export let value = 2\n"), optimize=False),
    ]
    assert len({key, *others}) == 6


def test_the_key_covers_the_llvm_tools(tmp_path: Path, tools: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    graph = _graph(tmp_path / "app", "print(1)\n")
    keys = [cache_key(graph, optimize=False)]
    (tools / "llc").write_text("#!/bin/sh\n# a new version\n")
    keys.append(cache_key(graph, optimize=False))
    (tools.parent / "lib").mkdir()
    (tools.parent / "lib/libLLVM.so.21").write_text("library")
    keys.append(cache_key(graph, optimize=False))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.setenv("LD_LIBRARY_PATH", str(elsewhere))
    keys.append(cache_key(graph, optimize=False))
    (elsewhere / "libLLVM.so.21").write_text("another library")
    keys.append(cache_key(graph, optimize=False))
    monkeypatch.setenv("LD_PRELOAD", str(elsewhere / "libLLVM.so.21"))
    keys.append(cache_key(graph, optimize=False))
    assert None not in keys and len(set(keys)) == 6
    (tools / "llc").unlink()
    assert cache_key(graph, optimize=False) is None


def test_the_checks_of_a_sanitizer_come_from_opt(tmp_path: Path, tools: Path) -> None:
    graph = _graph(tmp_path / "app", "fn main():\n    pass\n")
    keys = [cache_key(graph, optimize=False, sanitize=sanitize) for sanitize in (False, True)]
    (tools / "opt").write_text("#!/bin/sh\n# another version\n")
    assert cache_key(graph, optimize=False, sanitize=False) == keys[0]
    assert cache_key(graph, optimize=False, sanitize=True) != keys[1]


def test_the_key_covers_the_compiler(tmp_path: Path, tools: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    graph = _graph(tmp_path / "app", "print(1)\n")
    key = cache_key(graph, optimize=False)
    states = build_cache.compiler_states()
    assert any(path.endswith("std/language/core.sl") for path, *_ in states)
    for part in ("codegen/base.py", "llvmlite/ir/builder.py"):
        assert any(state[0].endswith(part) for state in states)
    monkeypatch.setattr(build_cache, "compiler_states", lambda: states[1:])
    assert cache_key(graph, optimize=False) != key


def test_an_entry_without_a_digest_is_not_cached(tmp_path: Path, tools: Path) -> None:
    graph = _graph(tmp_path / "app", "print(1)\n")
    graph.modules[graph.root_name].digest = ""
    assert cache_key(graph, optimize=False) is None
