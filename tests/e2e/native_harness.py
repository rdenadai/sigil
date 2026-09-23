from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).parents[2]


E2E_SKIP = pytest.mark.skipif(
    shutil.which("llc") is None or shutil.which("cc") is None,
    reason="native compiler toolchain is required",
)


def run_program(
    tmp_path: Path, source: str, *, capture_native_output: bool = False, input_data: str | None = None
) -> subprocess.CompletedProcess[str]:
    program = tmp_path / "program.sl"
    build_dir = tmp_path / "build"
    program.write_text(source)
    command = [sys.executable, "-m", "src.main", str(program), "--build-dir", str(build_dir)]
    if not capture_native_output:
        command.append("--run")
    result = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        input=input_data,
        check=False,
    )
    if capture_native_output and result.returncode == 0:
        return subprocess.run(
            [str(build_dir / "program")],
            cwd=ROOT,
            capture_output=True,
            text=True,
            input=input_data,
            check=False,
        )
    return result
