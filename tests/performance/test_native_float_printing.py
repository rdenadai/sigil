"""Printing floats costs about as much as printing integers, separately from the cost of compiling."""

import os
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]


def _cpu_seconds(tmp_path: Path, name: str, start: str, step: str) -> float:
    """The least CPU time of three runs that print half a million values of 16 or 17 digits."""
    program = tmp_path / f"{name}.sl"
    program.write_text(
        f"fn main() -> None:\n    let value: {name} = {start}\n    for _ in range(500000):\n"
        f"        value := {step}\n        print(value)\n"
    )
    compilation = compile_program(program, tmp_path / "build")
    assert compilation.returncode == 0, compilation.stderr
    times = []
    for _ in range(3):
        before = os.times()
        subprocess.run([str(tmp_path / "build" / name)], stdout=subprocess.DEVNULL, check=True, timeout=60)
        after = os.times()
        times.append(after.children_user - before.children_user + after.children_system - before.children_system)
    return min(times)


def test_printing_floats_is_not_much_slower_than_integers(tmp_path: Path) -> None:
    # About 2.5 times as long. The search with snprintf and strtod took 25 times as long.
    floats = _cpu_seconds(tmp_path, "float64", "0.1", "value * 1.0000071 + 0.3")
    integers = _cpu_seconds(tmp_path, "int64", "1000000000000000", "value + 12345678901")
    assert floats < 8 * integers, (floats, integers)
