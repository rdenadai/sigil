"""Each program of `tests/benchmarks/` prints what its Python model says, at a small size. Nothing is measured here."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.benchmarks.models import WORKLOADS
from tests.e2e.native_harness import E2E_SKIP, HANG_SECONDS, ROOT, compile_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

BENCHMARKS = ROOT / "tests/benchmarks"
PROGRAMS = BENCHMARKS / "programs"


def test_every_program_is_a_workload() -> None:
    assert {path.stem for path in PROGRAMS.glob("*.sl")} == set(WORKLOADS)
    assert json.loads((BENCHMARKS / "native/smoke.json").read_text()) == [
        {"name": name, "size": size, "expected": model(size)} for name, (model, size, _) in WORKLOADS.items()
    ]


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


@pytest.mark.skipif(sys.platform != "linux", reason="the GNU linker counts the allocations")
def test_kept_versions_stay_as_they_were_and_a_single_one_changes_in_place(tmp_path: Path) -> None:
    """The programs and the runner stop when an element of any version is wrong."""
    report = tmp_path / "versions.json"
    sizes = ["--size", "2100", "--rounds", "8", "--updates", "1", "2100", "--repeats", "1", "--output", str(report)]
    command = [sys.executable, BENCHMARKS / "persistent_versions/run.py", *sizes]

    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=HANG_SECONDS)

    assert result.returncode == 0, result.stderr
    cases = json.loads(report.read_text())["cases"]
    added = {(case["updates"], case["versions"]): case["vector"][0]["allocations"] for case in cases}
    # The clock and the loop make these few, also with a list.
    assert added[1, "one"] == added[2100, "one"] == cases[0]["list"][0]["allocations"] < 8
    # A path of three nodes in each round, and not the 66 leaves of the tree.
    assert 0 < added[1, "many"] < 8 * 30


@pytest.mark.skipif(sys.platform != "linux", reason="the GNU linker counts the allocations")
def test_the_integer_formatter_makes_one_allocation_for_each_text(tmp_path: Path) -> None:
    """The runner stops when the lengths of the texts are not those of its model."""
    report = tmp_path / "format.json"
    sizes = ["--count", "1000", "--repeats", "1", "--output", str(report)]
    command = [sys.executable, BENCHMARKS / "integer_format/run.py", *sizes]

    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=HANG_SECONDS)

    assert result.returncode == 0, result.stderr
    cases = json.loads(report.read_text())["cases"]
    assert [case["samples"]["new"][0]["allocations"] for case in cases] == [1, 1]


def test_the_phases_of_a_build_show_what_each_cache_saves(tmp_path: Path) -> None:
    report = tmp_path / "phases.json"
    command = [sys.executable, BENCHMARKS / "run.py", "--phases", "calls", "--repeats", "1", "--output", str(report)]

    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=HANG_SECONDS)

    assert result.returncode == 0, result.stderr
    [cases] = json.loads(report.read_text())["programs"].values()
    ran = {
        case: [name for name in ("analysis", "llc", "link") if sample["phases"][name]["cpu_s"] > 0]
        for case, [sample] in cases.items()
    }
    assert ran == {
        "same folder": ["link"],
        "new folder": ["analysis", "llc", "link"],
        "cold runtime": ["analysis", "llc", "link"],
    }
    for [sample] in cases.values():
        parts = sum(phase["cpu_s"] for phase in sample["phases"].values())
        assert abs(parts - sample["total"]["cpu_s"]) < 1e-6
