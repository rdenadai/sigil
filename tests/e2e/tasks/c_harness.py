"""Build and run C programs against the fiber and Task runtime."""

import os
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

import pytest

from tests.e2e.native_harness import ASAN_FLAGS, ROOT, pkg_config_libuv

RUNTIME = ROOT / "src/runtime"
FIBER = RUNTIME / "fiber/fiber.c"
EXECUTOR = RUNTIME / "tasks/executor.c"
UV_BACKEND = RUNTIME / "tasks/uv_backend.c"

# Every harness runs plain, and under AddressSanitizer with fiber annotations and UndefinedBehaviorSanitizer.
MODES = [pytest.param(False, id="plain"), pytest.param(True, id="asan")]


# libuv closes files with a direct system call. ThreadSanitizer does not see it, and reports the next loop that
# gets the same descriptor number.
TSAN_SUPPRESSIONS = "race:sigil_uv_loop\n"
TSAN_HARNESS = "harness-tsan"


@lru_cache(maxsize=3)
def _sanitizer_available(library: str) -> bool:
    if sys.platform != "linux":
        return False
    found = subprocess.run(["cc", f"-print-file-name={library}.so"], capture_output=True, text=True, check=True)
    return Path(found.stdout.strip()).is_file()


def run_until_started[Outcome: tuple[int, str, str]](run: Callable[[], Outcome]) -> Outcome:
    """Run a program built with ThreadSanitizer again while it ends before its first statement.

    Where the kernel picks addresses from a wide range, as in CI, the library often cannot place its memory. Then it
    refuses to start, or crashes without a word, and only the next start has other addresses.
    """
    outcome = run()
    for _ in range(60):
        status, output, errors = outcome
        crashed = status == -signal.SIGSEGV and errors == ""
        if output != "" or not crashed and "FATAL: ThreadSanitizer: unexpected memory mapping" not in errors:
            break
        outcome = run()
    return outcome


def _run(command: list[str], environment: dict[str, str] | None = None) -> tuple[int, str, str]:
    done = subprocess.run(command, capture_output=True, text=True, env=environment, check=False, timeout=60)
    return done.returncode, done.stdout, done.stderr


def run_tsan(command: list[str], environment: dict[str, str]) -> tuple[int, str, str]:
    """The status, stdout, and stderr of a program built with ThreadSanitizer."""
    return run_until_started(lambda: _run(command, environment))


@lru_cache(maxsize=1)
def _threads_run_under_tsan() -> bool:
    if not _sanitizer_available("libtsan"):
        return False
    with tempfile.TemporaryDirectory() as directory:
        program = Path(directory) / "probe"
        source = "int main(void) { return 0; }"
        built = subprocess.run(
            ["cc", "-fsanitize=thread", "-x", "c", "-", "-o", str(program)], input=source, text=True, check=False
        )
        return built.returncode == 0 and run_until_started(lambda: _run([str(program)]))[0] == 0


def require_tsan() -> None:
    if not _threads_run_under_tsan():
        pytest.skip("ThreadSanitizer does not work on this machine")


def tsan_environment(directory: Path) -> dict[str, str]:
    """The environment of a program built with ThreadSanitizer: a race ends it with status 66."""
    suppressions = directory / "tsan.supp"
    suppressions.write_text(TSAN_SUPPRESSIONS)
    return {**os.environ, "TSAN_OPTIONS": f"suppressions={suppressions}:halt_on_error=1:exitcode=66"}


def build_c(
    directory: Path,
    source: str,
    sources: list[Path],
    *,
    asan: bool = False,
    tsan: bool = False,
    libuv: bool = False,
    optimize: bool = False,
) -> Path:
    """Compile `source` with the given runtime files; skip when a required tool is unavailable."""
    if asan and not (_sanitizer_available("libasan") and _sanitizer_available("libubsan")):
        pytest.skip("The runtime of AddressSanitizer or UndefinedBehaviorSanitizer is unavailable")
    if tsan:
        require_tsan()
    flags: tuple[str, ...] = ()
    if libuv:
        found = pkg_config_libuv()
        if found is None:
            pytest.skip("libuv is not available through pkg-config")
        flags = found
    program = directory / "harness.c"
    program.write_text(source)
    output = directory / (TSAN_HARNESS if tsan else "harness")
    sanitizer = [*ASAN_FLAGS] if asan else []
    if tsan:
        sanitizer = ["-fsanitize=thread", "-pthread"]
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
    environment = {
        **tsan_environment(binary.parent),
        "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1:detect_stack_use_after_return=1",
    }
    command = [str(binary), *args]
    run = run_tsan if binary.name == TSAN_HARNESS else _run
    status, output, errors = run(command, environment)
    return subprocess.CompletedProcess(command, status, output, errors)


def run_c(
    tmp_path: Path, source: str, sources: list[Path], *, asan: bool, optimize: bool = False
) -> subprocess.CompletedProcess[str]:
    """Compile `source` with the given runtime files and run it."""
    return run_binary(build_c(tmp_path, source, sources, asan=asan, optimize=optimize))
