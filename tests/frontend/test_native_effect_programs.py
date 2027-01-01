"""Run effectful programs, one per computation shape, against recorded results.

The expected status and output of each program were recorded once from the
reference compiler, so this check does not run it again.
"""

import json
from pathlib import Path
import shutil
import subprocess

import pytest

PROGRAMS = Path(__file__).with_name("effect_programs")
EXPECTED = json.loads((PROGRAMS / "expected.json").read_text(encoding="utf-8"))


@pytest.mark.e2e
@pytest.mark.parametrize("shape", sorted(EXPECTED))
def test_native_effect_program_matches_the_recorded_result(shape: str, native_codegen: Path, tmp_path: Path) -> None:
    program = tmp_path / "program.sl"
    shutil.copyfile(PROGRAMS / f"{shape}.sl", program)
    build = subprocess.run(
        [native_codegen, "build", program.name, "--build-dir", "build"],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=120,
    )
    assert build.returncode == 0, build.stderr
    execution = subprocess.run([tmp_path / "build/program"], text=True, capture_output=True, timeout=30)
    assert (execution.returncode % 256, execution.stdout) == (EXPECTED[shape]["status"], EXPECTED[shape]["stdout"])
