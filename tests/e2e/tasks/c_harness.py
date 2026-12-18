"""Build and run C programs against the fiber and Task runtime."""

import os
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import pytest

from tests.e2e.native_harness import ROOT

RUNTIME = ROOT / "src/runtime"
FIBER = RUNTIME / "fiber/fiber.c"
EXECUTOR = RUNTIME / "tasks/executor.c"
UV_BACKEND = RUNTIME / "tasks/uv_backend.c"

# Every harness runs plain and under AddressSanitizer with fiber annotations.
MODES = [pytest.param(False, id="plain"), pytest.param(True, id="asan")]


@lru_cache(maxsize=1)
def _asan_available() -> bool:
    if sys.platform != "linux":
        return False
    found = subprocess.run(["cc", "-print-file-name=libasan.so"], capture_output=True, text=True, check=True)
    return Path(found.stdout.strip()).is_file()


@lru_cache(maxsize=1)
def libuv_flags() -> tuple[str, ...] | None:
    """Compiler and linker flags for libuv from pkg-config, or None when it is unavailable."""
    if shutil.which("pkg-config") is None:
        return None
    found = subprocess.run(["pkg-config", "--cflags", "--libs", "libuv"], capture_output=True, text=True, check=False)
    return tuple(found.stdout.split()) if found.returncode == 0 else None


def build_c(
    directory: Path, source: str, sources: list[Path], *, asan: bool, libuv: bool = False, optimize: bool = False
) -> Path:
    """Compile `source` with the given runtime files; skip when a required tool is unavailable."""
    if asan and not _asan_available():
        pytest.skip("AddressSanitizer runtime is unavailable")
    flags: tuple[str, ...] = ()
    if libuv:
        found = libuv_flags()
        if found is None:
            pytest.skip("libuv is not available through pkg-config")
        flags = found
    program = directory / "harness.c"
    program.write_text(source)
    output = directory / "harness"
    sanitizer = ["-fsanitize=address", "-fno-omit-frame-pointer"] if asan else []
    if optimize:
        sanitizer.append("-O2")
    built = subprocess.run(
        ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-g", *sanitizer, "-I", str(RUNTIME)]
        + [str(program), *map(str, sources), *flags, "-lm", "-o", str(output)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert built.returncode == 0, built.stderr
    return output


def run_binary(binary: Path, *args: str) -> subprocess.CompletedProcess[str]:
    environment = {**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1:detect_stack_use_after_return=1"}
    return subprocess.run(
        [str(binary), *args], capture_output=True, text=True, env=environment, check=False, timeout=60
    )


def run_c(
    tmp_path: Path, source: str, sources: list[Path], *, asan: bool, optimize: bool = False
) -> subprocess.CompletedProcess[str]:
    """Compile `source` with the given runtime files and run it."""
    return run_binary(build_c(tmp_path, source, sources, asan=asan, optimize=optimize))
