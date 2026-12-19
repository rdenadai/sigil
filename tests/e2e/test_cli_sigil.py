"""`sigil <file.sl>` runs a script from any working directory; link flags reach the real linker."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, ROOT, compile_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_script_runs_from_its_own_directory(tmp_path: Path) -> None:
    (tmp_path / "script.sl").write_text("#!/usr/bin/env sigil\nfn main():\n    print('hello')\n")
    environment = {**os.environ, "PYTHONPATH": str(ROOT)}

    result = subprocess.run(
        [sys.executable, "-m", "src.cli", "script.sl", "--", "--flag"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "hello\n"
    assert (tmp_path / "build" / "script").is_file()


def test_concurrent_runs_of_one_script_all_succeed(tmp_path: Path) -> None:
    (tmp_path / "script.sl").write_text("fn main():\n    print('hello')\n")
    environment = {**os.environ, "PYTHONPATH": str(ROOT)}
    command = [sys.executable, "-m", "src.cli", "script.sl"]
    runs = [
        subprocess.Popen(
            command, cwd=tmp_path, env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        for _ in range(6)
    ]
    results = [(run.communicate(timeout=300), run.returncode) for run in runs]
    assert [(stdout, status) for (stdout, _), status in results] == [("hello\n", 0)] * 6, results


def test_signal_exit_status_follows_the_shell_convention(tmp_path: Path) -> None:
    (tmp_path / "trap.sl").write_text(
        "fn divide(a: int32, b: int32) -> int32:\n    return a // b\n\nfn main():\n    print(divide(1, 0))\n"
    )
    environment = {**os.environ, "PYTHONPATH": str(ROOT)}
    result = subprocess.run(
        [sys.executable, "-m", "src.cli", "trap.sl"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert result.returncode == 128 + signal.SIGILL, result.stderr


def test_link_flags_link_a_library(tmp_path: Path) -> None:
    program = tmp_path / "main.sl"
    program.write_text("fn main():\n    print(1)\n")
    result = compile_program(program, tmp_path / "build", "--link-lib=m", f"--link-search={tmp_path}", "--run")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


def test_missing_library_is_a_link_error(tmp_path: Path) -> None:
    program = tmp_path / "main.sl"
    program.write_text("fn main():\n    print(1)\n")
    result = compile_program(program, tmp_path / "build", "--link-lib=sigil_missing_library")
    assert result.returncode != 0
    assert "sigil_missing_library" in result.stderr
    assert "--- stderr ---" in result.stderr
