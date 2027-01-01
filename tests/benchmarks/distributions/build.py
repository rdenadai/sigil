"""Compile the programs of this folder, for the scripts next to this one."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MODES: dict[str, tuple[str, ...]] = {"default": (), "optimize": ("--optimize",)}


def build(program: str, folder: Path, mode: str = "default") -> Path:
    """The executable of one of the programs, such as `replay`."""
    target = folder / mode / program
    command = [sys.executable, "-m", "src.main", str(HERE / f"{program}.sl"), "--build-dir", str(target), *MODES[mode]]
    subprocess.run(command, cwd=ROOT, check=True)
    return target / program
