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


def run_program(tmp_path: Path, source: str) -> subprocess.CompletedProcess[str]:
    program = tmp_path / "program.sl"
    build_dir = tmp_path / "build"
    program.write_text(source)
    return subprocess.run(
        [sys.executable, "-m", "src.main", str(program), "--run", "--build-dir", str(build_dir)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
