"""Measure the case loop of a property test, and the shrinking of a failure, apart from compiling.

Coverage program: docs/examples/02-intermediate/20b-property-tests.sl.
"""

import os
import subprocess
from pathlib import Path

import pytest

from src.properties import PropertySettings, run_property
from tests.e2e.native_harness import E2E_SKIP, compile_program

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]

SOURCE = """fn reversed(items: list[int64]) -> list[int64]:
    let out: list[int64] = []
    for item in items:
        out.append(item)
    out.reverse()
    return out

test 'holds'(items: list[int64]):
    assert_eq(reversed(reversed(items)), items)

test 'fails'(items: list[int64]):
    assert_eq(reversed(items), items)
"""


def _cpu_seconds() -> float:
    """Processor time of this process and its children: other jobs on the machine do not change it much."""
    times = os.times()
    return times.user + times.system + times.children_user + times.children_system


def test_ten_thousand_cases_and_a_shrink_are_fast(tmp_path: Path) -> None:
    program = tmp_path / "program.sl"
    program.write_text(SOURCE)
    compilation = compile_program(program, tmp_path / "build", "--test", "--filter", "holds")
    assert compilation.returncode == 0, compilation.stderr
    binary = tmp_path / "build/program.test"

    started = _cpu_seconds()
    arguments = [binary, "0", "run", "0", "", tmp_path / "status", "42", "0", "10000"]
    subprocess.run(arguments, check=True, timeout=30)
    cases = _cpu_seconds() - started
    # The bounds are loose: they catch a cost that grows out of hand, not noise.
    assert cases < 3.0, f"10000 cases took {cases:.2f}s"

    started = _cpu_seconds()
    settings = PropertySettings(seed=42, replay_saved=False)
    _, report = run_property(binary, 1, "fails", settings, 30, failures=binary.with_suffix(".json"), capture=True)
    shrink = _cpu_seconds() - started
    assert report.counterexample == {"items": "[0, 1]"}
    assert shrink < 5.0, f"shrinking took {shrink:.2f}s"
    print(f"10000 cases: {cases:.2f}s, a failure and its shrinking: {shrink:.2f}s")
