"""Run a C export alongside main. Coverage program: docs/examples/04-expert/28-c-ffi.sl."""

from pathlib import Path
import subprocess

import pytest


@pytest.mark.e2e
@pytest.mark.parametrize(
    "flags", [("--emit=exe", "--emit=header"), ("--emit", "header", "--emit=exe", "--emit=header")]
)
def test_legacy_run_publishes_header_and_executes_program(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, flags: tuple[str, ...]
) -> None:
    compiler, environment = standalone_linker
    source = tmp_path / "demo.sl"
    source.write_text("extern 'C' fn answer() -> int32:\n    return 42\n\nfn main() -> None:\n    print(answer())\n")
    result = subprocess.run(
        [compiler, "legacy", source, "--run", *flags], env=environment, capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"
    assert (tmp_path / "build/demo").is_file()
    assert "int32_t answer(void);" in (tmp_path / "build/demo.h").read_text()


@pytest.mark.parametrize(
    ("flags", "message", "status"),
    [
        (["legacy", "--run", "--emit=exe", "--emit=bad"], "argument --emit: invalid choice: 'bad'", 2),
        (["legacy", "--check", "--emit="], "argument --emit: invalid choice: ''", 2),
        (["legacy", "--run", "--emit=header"], "--run requires --emit=exe", 1),
        (["run", "--emit=exe"], "--emit=exe", 2),
    ],
)
def test_invalid_emit_fails_before_build(
    native_codegen: Path, tmp_path: Path, flags: list[str], message: str, status: int
) -> None:
    source = tmp_path / "demo.sl"
    source.write_text("print(42)\n")
    result = subprocess.run([native_codegen, *flags, source], capture_output=True, text=True, timeout=30)
    assert result.returncode == status, result.stderr
    assert message in result.stderr
    assert not result.stdout
    assert not (tmp_path / "build").exists()
