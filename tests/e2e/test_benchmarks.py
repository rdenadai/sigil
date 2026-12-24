"""Each program of `benchmarks/` prints what its Python model says, at a small size. Nothing is measured here."""

import subprocess
from pathlib import Path

import pytest

from benchmarks.models import WORKLOADS
from tests.e2e.native_harness import E2E_SKIP, HANG_SECONDS, ROOT, compile_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAMS = ROOT / "benchmarks/programs"


def test_every_program_is_a_workload() -> None:
    assert {path.stem for path in PROGRAMS.glob("*.sl")} == set(WORKLOADS)


@pytest.mark.parametrize("options", [(), ("--optimize",)], ids=["plain", "optimized"])
@pytest.mark.parametrize("name", WORKLOADS)
def test_program_agrees_with_its_model(tmp_path: Path, name: str, options: tuple[str, ...]) -> None:
    model, size, _ = WORKLOADS[name]
    compiled = compile_program(PROGRAMS / f"{name}.sl", tmp_path, *options)
    assert compiled.returncode == 0, compiled.stderr

    result = subprocess.run(
        [str(tmp_path / name), str(size)], capture_output=True, text=True, check=False, timeout=HANG_SECONDS
    )

    assert (result.stdout.strip(), result.stderr, result.returncode) == (model(size), "", 0)
