"""Start the child process that evaluates code, and keep the C runtime that it loads and the values that it found."""

from __future__ import annotations

import json
import os
import shutil
import signal
import struct
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from src.build_cache import compiler_changed, compiler_states, file_state
from src.comptime.values import FORMATS, Value
from src.runtime_sources import DIGEST_SYMBOLS, MATRIX_SYMBOLS, REGEX_SYMBOLS

FOLDER = ".sigil-comptime"
MEMORY = 256 * 1024 * 1024
STACK = 8 * 1024 * 1024
SIZE = 1024 * 1024
# The processor time of the evaluations has its own limit. This one only ends a child that does not run at all, so it is
# long enough for the most loaded machine.
WALL_SECONDS = 600.0
_MAX_VALUES = 512
_SOURCE = Path(__file__).resolve().parents[1]
# The natives outside of the runtime that every program has, and that pure code can call.
_OPTIONAL_SYMBOLS = (MATRIX_SYMBOLS, REGEX_SYMBOLS, DIGEST_SYMBOLS)
UNLIMITED = 2**62


class Runner:
    """Evaluates in `folder`, the build folder of a program. With `check`, it reads that folder and never writes.

    `optimize` is the choice of the build: the evaluator then loads the C runtime from the objects of the program.
    """

    def __init__(self, folder: Path, *, check: bool, optimize: bool = False) -> None:
        self._folder = folder / FOLDER
        self._build = folder
        self._check = check
        self._optimize = optimize

    def run(
        self,
        ir_text: str,
        expressions: Sequence[dict[str, Any]],
        seconds: float,
        *,
        wall_seconds: float = WALL_SECONDS,
        steps: int = UNLIMITED,
        total_steps: int = UNLIMITED,
    ) -> list[dict[str, Any]] | None:
        """Return the outcome of each expression; None when a check cannot, or does not wait to, evaluate them.

        `seconds` is the processor time of all expressions, without the start of the child and its code generation.
        `steps` limits each expression, and `total_steps` all of them.
        """
        runtime = self.runtime(full=any(symbols.search(ir_text) for symbols in _OPTIONAL_SYMBOLS))
        if runtime is None:
            return None
        job = {
            "runtime": str(runtime),
            "seconds": seconds,
            "memory": MEMORY,
            "stack": STACK,
            "size": SIZE,
            "steps": steps,
            "total_steps": total_steps,
            "sizes": {name: struct.calcsize(code) for name, code in FORMATS.items()},
            "expressions": list(expressions),
        }
        path = os.pathsep.join([str(_SOURCE.parent), *filter(None, [os.environ.get("PYTHONPATH")])])
        child = subprocess.Popen(
            [sys.executable, "-m", "src.comptime.child"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={**os.environ, "PYTHONPATH": path},
            start_new_session=True,
        )
        try:
            answer, problem = child.communicate(
                json.dumps(job).encode() + b"\n" + ir_text.encode(), timeout=wall_seconds
            )
        except subprocess.TimeoutExpired:
            if self._check:
                return None
            return [{"failure": "blocked", "steps": 0, "seconds": 0.0} for _ in expressions]
        finally:
            if child.returncode is None:
                # The child has a session of its own, so this also ends the expression that it runs.
                os.killpg(child.pid, signal.SIGKILL)
                child.communicate()
        if child.returncode != 0:
            raise RuntimeError(f"the compile-time evaluation stopped: {problem.decode(errors='replace').strip()}")
        return json.loads(answer)

    def runtime(self, *, full: bool = False) -> Path | None:
        """The C runtime as a shared library, with the natives of _OPTIONAL_SYMBOLS or not.

        A check uses one that a build left.
        """
        from src import main, runtime_sources
        from src.runtime_build import cached_runtime_inputs, link_with_runtime

        compiler = shutil.which(main.c_compiler())
        if compiler is None:
            if self._check:
                return None
            raise RuntimeError(f"command not found: {main.c_compiler()}")
        base = [*runtime_sources.runtime_inputs(), *runtime_sources.generator_runtime_inputs()]
        # The matrix kernels take as long to compile as all the rest, and few programs evaluate them.
        everything = [
            *base,
            *runtime_sources.matrix_runtime_inputs(),
            *runtime_sources.regex_runtime_inputs(),
            *runtime_sources.digest_runtime_inputs(),
        ]
        sources = everything if full else base
        flags = runtime_sources.OPTIMIZED_RUNTIME if self._optimize else ()
        library = self._library(compiler, sources, flags)
        other_flags = () if self._optimize else runtime_sources.OPTIMIZED_RUNTIME
        others = (
            [(everything, flags), (sources, other_flags), (everything, other_flags)]
            if self._check
            else [(everything, flags)]
        )
        for found in (library, *(self._library(compiler, *other) for other in others)):
            if found.is_file() and not found.is_symlink() and not self._folder.is_symlink():
                return found
        if self._check:
            return None
        self._make_folder()
        objects = cached_runtime_inputs(sources, self._build, compiler, main.run_command, cflags=flags)
        with NamedTemporaryFile(dir=self._folder, prefix=".new-", delete=False) as file:
            staged = Path(file.name)
        try:
            command = [compiler, "-shared", "-fPIC", *objects, "-o", str(staged), "-lm"]
            link_with_runtime(command, objects, main.run_command)
            staged.replace(library)
        finally:
            staged.unlink(missing_ok=True)
        return library

    def _library(self, compiler: str, sources: list[str], flags: Sequence[str]) -> Path:
        files = sorted(path for path in (_SOURCE / "runtime").rglob("*") if path.suffix in {".c", ".h"})
        states = [file_state(path) for path in (*files, Path(compiler).resolve(), *map(Path, sources))]
        return self._folder / f"runtime-{sha256(repr((states, flags)).encode()).hexdigest()[:32]}.so"

    def _make_folder(self) -> None:
        if self._folder.is_symlink():
            raise RuntimeError(f"refusing to write through the symlink '{self._folder}'")
        self._folder.mkdir(parents=True, exist_ok=True)

    # The values of earlier builds, by a digest of the code that gave them.

    def _value_path(self, digest: str) -> Path:
        key = sha256(repr((digest, sys.version, compiler_states())).encode()).hexdigest()
        return self._folder / f"{key}.json"

    def known_value(self, digest: str) -> Value | None:
        if self._folder.is_symlink():
            return None
        try:
            known = json.loads(self._value_path(digest).read_text())
            return Value(**known)
        except (OSError, ValueError, TypeError):
            return None

    def keep_value(self, digest: str, value: Value) -> None:
        """Save a value. A failure only costs the next build another evaluation."""
        if self._check or compiler_changed():
            return
        try:
            self._make_folder()
            with NamedTemporaryFile("w", dir=self._folder, prefix=".new-", delete=False) as file:
                json.dump(asdict(value), file)
            Path(file.name).replace(self._value_path(digest))
            values = sorted(self._folder.glob("*.json"), key=lambda path: path.lstat().st_mtime_ns)
            for path in values[:-_MAX_VALUES]:
                path.unlink(missing_ok=True)
        except (OSError, RuntimeError):
            pass
