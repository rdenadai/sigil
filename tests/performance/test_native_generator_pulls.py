"""Generator pull and creation cost for docs/examples/04-expert/21b-generators.sl."""

import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program
from tests.performance.processor_time import cheapest, cpu_seconds

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]


def test_generator_pulls_and_short_generators_stay_cheap(tmp_path: Path) -> None:
    source = tmp_path / "pulls.sl"
    build_dir = tmp_path / "build"
    source.write_text(
        """fn upto(limit: int32) -> Iterator[int32]:
    let current: int32 = 0
    loop current < limit:
        yield current
        current := current + 1

fn pair(value: int32) -> Iterator[int32]:
    yield value
    yield value + 1

fn main() -> Result[None, PipelineError]:
    let total: int64 = 0
    for value in upto(2000000):
        total := total + int64(value)
    for index in range(200000):
        for value in pair(index):
            total := total + int64(value)
    print(total)
    return Ok(None)
"""
    )
    compilation = compile_program(source, build_dir)
    assert compilation.returncode == 0, compilation.stderr

    def run() -> float:
        started = cpu_seconds()
        result = subprocess.run([str(build_dir / "pulls")], capture_output=True, check=False, timeout=30)
        elapsed = cpu_seconds() - started
        assert result.returncode == 0, result.stderr
        assert result.stdout == b"2039999000000\n"
        return elapsed

    # About 2.4 million pulls and 200000 fibers; a context switch costs nanoseconds.
    assert cheapest(run, 3.0) < 3.0
