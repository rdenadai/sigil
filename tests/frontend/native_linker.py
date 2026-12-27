"""Invoke the standalone compiler with the environment selected by its test fixture."""

from pathlib import Path
import subprocess


def invoke(toolchain: tuple[Path, dict[str, str]], source: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    compiler, environment = toolchain
    return subprocess.run(
        [compiler, *arguments],
        cwd=source.parent.parent,
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=40,
    )
