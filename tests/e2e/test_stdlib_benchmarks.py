"""Each stdlib workload prints what Python says it must, at a small count. Nothing is timed here."""

import subprocess
import sys
from pathlib import Path

import pytest

from tests.benchmarks.stdlib import CASES
from tests.e2e.native_harness import E2E_SKIP, HANG_SECONDS, ROOT, compile_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

STDLIB = ROOT / "tests/benchmarks/stdlib"


def test_every_program_has_cases() -> None:
    assert {path.stem for path in STDLIB.glob("*.sl")} == {case.program for case in CASES.values()}


@pytest.mark.parametrize("options", [(), ("--optimize",)], ids=["plain", "optimized"])
@pytest.mark.parametrize("program", sorted({case.program for case in CASES.values()}))
def test_workloads_agree_with_python(tmp_path: Path, program: str, options: tuple[str, ...]) -> None:
    compiled = compile_program(STDLIB / f"{program}.sl", tmp_path, *options)
    assert compiled.returncode == 0, compiled.stderr

    for name, case in CASES.items():
        if case.program != program:
            continue
        # More than once over the inputs of every case
        command = [str(tmp_path / program), *case.arguments, "13"]
        result = subprocess.run(command, capture_output=True, check=False, timeout=HANG_SECONDS)

        assert (result.stdout.decode(), result.stderr, result.returncode) == (case.expected(13), b"", 0), name


@pytest.mark.skipif(sys.platform != "linux", reason="LD_PRELOAD counts the allocations")
def test_the_runner_counts_allocations_that_grow_with_the_operations() -> None:
    command = [sys.executable, STDLIB / "measure.py", "url_parse", "--pairs", "1", "--count", "100"]

    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=HANG_SECONDS)

    assert result.returncode == 0, result.stderr
    line = next(line for line in result.stdout.splitlines() if line.startswith("url_parse"))
    allocations, size = map(float, line.split()[-2:])
    assert allocations > 1 and size > allocations
