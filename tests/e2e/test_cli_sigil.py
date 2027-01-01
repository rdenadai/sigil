"""`sigil <file.sl>` runs a script from any working directory; link flags reach the real linker."""

from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compiler_command, ROOT, compile_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_script_runs_from_its_own_directory(tmp_path: Path) -> None:
    (tmp_path / "script.sl").write_text("#!/usr/bin/env sigil\nfn main():\n    print('hello')\n")
    environment = {**os.environ, "PYTHONPATH": str(ROOT)}

    result = subprocess.run(
        [*compiler_command(), "script.sl", "--", "--flag"],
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
    command = [*compiler_command(), "script.sl"]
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
        [*compiler_command(), "trap.sl"],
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


@pytest.mark.parametrize("command", ["run", "build"])
def test_script_cannot_replace_its_own_source(tmp_path: Path, command: str) -> None:
    source = tmp_path / "tool"
    original = "fn main():\n    print(42)\n"
    source.write_text(original)
    result = subprocess.run(
        [*compiler_command(), command, "--build-dir", str(tmp_path), str(source)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert source.read_text() == original
    assert result.returncode == 1
    assert "would overwrite the source file" in result.stderr


def test_script_preserves_symlinked_executable(tmp_path: Path) -> None:
    source = tmp_path / "tool.sl"
    source.write_text("fn main():\n    print(42)\n")
    destination = tmp_path / "build" / "tool"
    destination.parent.mkdir()
    destination.symlink_to(source)
    result = subprocess.run([*compiler_command(), str(source)], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert destination.is_symlink()
    assert result.returncode == 1
    assert "symlinked artifact" in result.stderr


def test_extensionless_script_forwards_arguments_without_shadowing_commands(tmp_path: Path) -> None:
    script = tmp_path / "tool"
    script.write_text("import std.system.env as env\nfn main():\n    for arg in env.args():\n        print(arg)\n")
    (tmp_path / "run").write_text("fn main():\n    print('shadow')\n")
    for prefix in ([], ["run"]):
        result = subprocess.run(
            [*compiler_command(), *prefix, "tool", "--", "two words", "--verbose"],
            cwd=tmp_path,
            env={**os.environ, "PYTHONPATH": str(ROOT)},
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert (result.returncode, result.stdout, result.stderr) == (0, "two words\n--verbose\n", "")
