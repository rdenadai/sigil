"""Reuse the object file of a program whose sources, compiler, and options did not change.

Only the work that reads Sigil code is cached: analysis, code generation, `opt`, and `llc`. The link always runs,
because its result also depends on C libraries, linker scripts, and environment variables that no list covers; it
is a small part of a build, and `src/runtime_build.py` caches the objects of the C runtime. The sources are always
parsed: only the module graph knows which files a program imports, and an added file can change that.

An entry is one file, replaced atomically and read whole, and it is saved from the private folder of its build
(`src/build_files.py`), so builds that run at the same time need no lock. It
starts with the digest of its contents; one that does not match is a miss, and the build writes it again.
"""

from __future__ import annotations

import json
import os
import platform
import re
import sys
import time
from dataclasses import asdict, dataclass
from functools import cache
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from shutil import which
from tempfile import NamedTemporaryFile

from src.module_graph import ModuleGraph
from src.runtime_sources import RuntimeParts

CACHE_FOLDER = ".sigil-cache"
MAX_CACHE_BYTES = 64 * 1024 * 1024
_FORMAT = 1
_STARTED = time.time_ns()
# File times have a coarse step, and the compiler loads its modules a moment before this one.
_SETTLED_NS = 2_000_000_000


@dataclass(frozen=True, slots=True)
class CachedBuild:
    """What a build produced before the link: its LLVM IR, the optimized IR, the object, and the runtime that it links."""

    llvm_ir: bytes
    optimized_ir: bytes
    object_file: bytes
    runtime_parts: RuntimeParts

    def write(self, ir: Path, optimized_ir: Path, object_file: Path) -> None:
        """Put back the files that a full build would leave in the build folder."""
        ir.write_bytes(self.llvm_ir)
        if self.optimized_ir:
            optimized_ir.write_bytes(self.optimized_ir)
        object_file.write_bytes(self.object_file)


def file_state(path: Path) -> tuple[str, int, int, int, int, int]:
    """Identify the contents of a file without reading it: a program can set the other times, but not ctime."""
    status = path.stat()
    return str(path), status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns, status.st_ctime_ns


@cache
def compiler_states() -> tuple[tuple[str, int, int, int, int, int], ...]:
    """The source files of this compiler and of llvmlite, with the LLVM library that prints the IR."""
    source = Path(__file__).resolve().parent
    files = [
        *sorted(source.rglob("*.py")),
        source / "std" / "language" / "core.sl",
    ]  # Every module has the core protocols.
    llvmlite = find_spec("llvmlite")
    for folder in llvmlite.submodule_search_locations or () if llvmlite is not None else ():
        files += sorted(Path(folder).rglob("*.py"))
        files += sorted(path for path in (Path(folder) / "binding").glob("*llvmlite*") if path.is_file())
    return tuple(map(file_state, files))


def compiler_changed() -> bool:
    """Whether someone is editing the compiler: the running code may be older than the files of a key."""
    return any(state[5] > _STARTED - _SETTLED_NS for state in compiler_states())


def _tool_states(name: str) -> list[object] | None:
    """An LLVM tool, the LLVM libraries beside it, and what decides where its other libraries come from."""
    found = which(name)
    if found is None:
        return None
    tool = Path(found).resolve()
    search = [os.environ.get(variable, "") for variable in ("LD_LIBRARY_PATH", "LD_PRELOAD")]
    folders = [tool.parent.parent / "lib", *map(Path, filter(None, search[0].split(":")))]
    libraries = [path for folder in folders for path in sorted(folder.glob("libLLVM*")) if path.is_file()]
    libraries += [path for path in map(Path, re.split(r"[ :]", search[1])) if path.is_file()]
    # The dynamic linker rebuilds its cache whenever a system library is installed.
    linker_cache = [path for path in (Path("/etc/ld.so.cache"),) if path.is_file()]
    states = [file_state(path) for path in (tool, *libraries, *linker_cache)]
    return [found, states, search]


def cache_key(graph: ModuleGraph, *, optimize: bool, **options: bool) -> str | None:
    """Return the digest of everything that decides the object file, or None when it cannot be known.

    `options` are the other settings of the build that change the generated code.
    """
    # `opt` also adds the checks of `sigil test --sanitize`.
    names = ("opt", "llc") if optimize or options.get("sanitize") else ("llc",)
    tools = [_tool_states(name) for name in names]
    modules = [(name, graph.modules[name].filename, graph.modules[name].digest) for name in graph.initialization_order]
    if None in tools or not all(digest for *_, digest in modules):
        return None
    machine = (sys.version, sys.platform, platform.machine())
    parts = (_FORMAT, machine, compiler_states(), tools, optimize, sorted(options.items()), graph.root_name, modules)
    return sha256(repr(parts).encode()).hexdigest()


class BuildCache:
    """The entries of one build folder, the oldest dropped when they take more than `MAX_CACHE_BYTES`."""

    def __init__(self, build_dir: Path) -> None:
        self._folder = build_dir / CACHE_FOLDER

    def load(self, key: str | None) -> CachedBuild | None:
        if key is None or self._folder.is_symlink():
            return None
        path = self._folder / key
        try:
            if path.is_symlink():
                return None
            contents = path.read_bytes()
            digest, body = contents[:64], contents[65:]
            if sha256(body).hexdigest().encode() != digest:
                return None
            header, _, data = body.partition(b"\n")
            fields = json.loads(header)
            first, second = fields["ir"], fields["ir"] + fields["optimized"]
            os.utime(path)
            return CachedBuild(data[:first], data[first:second], data[second:], RuntimeParts(**fields["runtime"]))
        except (OSError, ValueError, KeyError):
            return None

    def save(
        self, key: str | None, ir: Path, optimized_ir: Path, object_file: Path, runtime_parts: RuntimeParts
    ) -> None:
        """Save the files of a build that just ran; `optimized_ir` exists only when it optimized."""
        try:
            optimized = optimized_ir.read_bytes() if optimized_ir.exists() else b""
            self.store(key, CachedBuild(ir.read_bytes(), optimized, object_file.read_bytes(), runtime_parts))
        except OSError:
            pass  # The link reports a missing object.

    def store(self, key: str | None, build: CachedBuild) -> None:
        """Save a build. A failure only costs the next build its shortcut."""
        if key is None or self._folder.is_symlink():
            return
        if compiler_changed():
            return
        fields = {
            "ir": len(build.llvm_ir),
            "optimized": len(build.optimized_ir),
            "runtime": asdict(build.runtime_parts),
        }
        body = json.dumps(fields).encode() + b"\n" + build.llvm_ir + build.optimized_ir + build.object_file
        if len(body) > MAX_CACHE_BYTES:
            return  # It would push out every other entry, and then itself.
        temporary = None
        try:
            self._folder.mkdir(exist_ok=True)
            with NamedTemporaryFile(dir=self._folder, prefix=".new-", delete=False) as file:
                temporary = Path(file.name)
                file.write(sha256(body).hexdigest().encode() + b"\n" + body)
            temporary.replace(self._folder / key)
            self._trim()
        except OSError:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _trim(self) -> None:
        entries = []
        for path in self._folder.iterdir():
            try:
                status = path.lstat()
            except FileNotFoundError:
                continue  # Another build dropped it.
            entries.append((status.st_mtime_ns, status.st_size, path))
        kept = 0
        for _, size, path in sorted(entries, reverse=True):
            kept += size
            if kept > MAX_CACHE_BYTES:
                path.unlink(missing_ok=True)
