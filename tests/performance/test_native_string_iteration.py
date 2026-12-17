"""Exercise iteration throughput separately from the cost of compiling."""

import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]


def test_iterating_long_utf8_input(tmp_path: Path) -> None:
    source = tmp_path / "scan.sl"
    build_dir = tmp_path / "build"
    source.write_text(
        """fn main() -> Result[None, PipelineError]:
    let text = input()
    let emoji = 0
    let last: int64 = -1
    for index, scalar in text:
        last := index
        if scalar == c'🙂':
            emoji += 1
    let accents = 0
    for scalar in iter(text):
        if scalar == c'é':
            accents += 1
    print(last)
    print(emoji)
    print(accents)
    return Ok(None)
""",
        encoding="utf-8",
    )
    compilation = compile_program(source, build_dir)
    assert compilation.returncode == 0, compilation.stderr

    groups = 100_000
    result = subprocess.run(
        [str(build_dir / "scan")],
        input="Aé中🙂".encode() * groups + b"\n",
        capture_output=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{groups * 4 - 1}\n{groups}\n{groups}\n".encode()
