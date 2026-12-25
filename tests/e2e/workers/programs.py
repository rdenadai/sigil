"""Run programs with workers: as sigilc builds them, and again under each sanitizer."""

from __future__ import annotations

import subprocess
from pathlib import Path

from tests.e2e.native_harness import (
    asan_binary,
    compile_program,
    require_asan,
    run_asan_binary,
    tsan_binary,
)
from tests.e2e.tasks.c_harness import require_tsan, run_tsan, tsan_environment

HEADER = "import std.concurrent.worker as worker\nfrom std.concurrent.worker import Worker, WorkerError\n\n"


def build(tmp_path: Path, source: str) -> Path:
    program = tmp_path / "program.sl"
    program.write_text(HEADER + source)
    result = compile_program(program, tmp_path / "build")
    assert result.returncode == 0, result.stderr
    return tmp_path / "build/program"


def run(
    binary: Path, *, stdin: str = "", timeout: int = 30, environment: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(binary)], input=stdin, capture_output=True, text=True, check=False, timeout=timeout, env=environment
    )


def run_everywhere(tmp_path: Path, source: str, expected: str, *, status: int = 0, stderr: str = "") -> None:
    """Expect the same output natively, under AddressSanitizer with leaks, and under ThreadSanitizer."""
    binary = build(tmp_path, source)
    plain = run(binary)
    assert (plain.returncode, plain.stdout, plain.stderr) == (status, expected, stderr)
    require_asan()
    checked = run_asan_binary(asan_binary(tmp_path, tmp_path / "build/program.ll"))
    assert (checked.returncode, checked.stdout, checked.stderr) == (status, expected, stderr)
    run_with_tsan(tmp_path, expected, status=status, stderr=stderr)


def run_with_tsan(tmp_path: Path, expected: str, *, status: int = 0, stderr: str | None = "") -> None:
    """Run the program of an earlier build under ThreadSanitizer. `stderr` is None when its order can change."""
    require_tsan()
    raced = run_tsan([str(tsan_binary(tmp_path, tmp_path / "build/program.ll"))], tsan_environment(tmp_path))
    assert raced == (status, expected, raced[2] if stderr is None else stderr), raced[2]
