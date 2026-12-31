"""A build can name the target it builds for."""

from pathlib import Path
import subprocess

import pytest

PROGRAM = """fn main() -> None:
    let answer: int32 = 42
    print(answer)
"""


def build(binary: Path, environment: dict[str, str], folder: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    """Build the program of the test for the target the arguments name."""
    (folder / "main.sl").write_text(PROGRAM, encoding="utf-8")
    return subprocess.run(
        [binary, "build", *arguments, "main.sl"],
        cwd=folder,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.e2e
def test_native_build_for_the_target_of_the_host(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    binary, environment = standalone_linker
    result = build(binary, environment, tmp_path, "--target", "x86_64-unknown-linux-gnu")
    assert result.returncode == 0, result.stderr
    program = tmp_path / "build" / "main"
    assert program.is_file()
    run = subprocess.run([program], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "42"


@pytest.mark.e2e
def test_native_build_for_another_architecture_needs_its_own_runtime(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    binary, environment = standalone_linker
    # The runtime of the host cannot serve a program of another architecture.
    without = {name: value for name, value in environment.items() if name != "SIGIL_RUNTIME_ARCHIVE"}
    result = build(binary, without, tmp_path, "--target", "aarch64-linux-gnu")
    assert result.returncode != 0
    assert "SIGIL_RUNTIME_ARCHIVE" in result.stdout + result.stderr


@pytest.mark.e2e
def test_native_build_reports_a_target_that_the_compiler_does_not_know(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    binary, environment = standalone_linker
    # The family of the target is unknown, so the answer about the target comes
    # before the runtime of the target.
    without = {name: value for name, value in environment.items() if name != "SIGIL_RUNTIME_ARCHIVE"}
    result = build(binary, without, tmp_path, "--target", "riscv64-unknown-linux-gnu")
    assert result.returncode != 0
    assert "no target" in result.stdout + result.stderr


@pytest.mark.e2e
def test_native_build_refuses_a_target_of_another_system(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    binary, environment = standalone_linker
    # The driver links the programs of Linux only.
    archive = environment.get("SIGIL_RUNTIME_ARCHIVE") or f"{binary}.runtime.a"
    result = build(
        binary, {**environment, "SIGIL_RUNTIME_ARCHIVE": archive}, tmp_path, "--target", "x86_64-apple-darwin"
    )
    assert result.returncode != 0
    assert "Linux targets only" in result.stdout + result.stderr
