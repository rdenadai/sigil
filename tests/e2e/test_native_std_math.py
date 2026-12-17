"""Native coverage for docs/examples/02-intermediate/12b-standard-math.sl."""

import shutil
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = E2E_SKIP


@pytest.mark.parametrize("optimize", [False, True], ids=["default", "optimized"])
def test_std_math_from_outside_the_compiler(tmp_path: Path, optimize: bool) -> None:
    if optimize and shutil.which("opt") is None:
        pytest.skip("opt is required for optimized native tests")
    (tmp_path / "math.sl").write_text("export const value: int32 = 42\n")
    (tmp_path / "bridge.sl").write_text("from std.math import clamp\nexport clamp\n")
    result = run_program(
        tmp_path,
        """import math
import std.math as m
import std.math
from bridge import clamp

fn main() -> None:
    let zero: float64 = 0.0
    let nan = zero / zero
    let infinity = float64(1) / zero
    assert(clamp(x=7, low=0, high=5) == float64(5))
    assert(clamp(x=-1, low=0, high=5) == zero)
    assert(clamp(x=3, low=0, high=5) == float64(3))
    assert(m.is_nan(m.clamp(nan, 0, 1)))
    assert(not m.is_nan(m.PI))
    assert(not m.is_finite(infinity))
    assert(not m.is_finite(nan))
    assert(m.is_finite(m.E))
    assert(std.math.TAU == float64(2) * m.PI)
    assert(m.degrees(m.PI) == float64(180))
    assert(m.radians(180) == m.PI)
    print(math.value)
""",
        capture_native_output=True,
        optimize=optimize,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


@pytest.mark.parametrize(("low", "high"), [("2.0", "1.0"), ("nan", "1.0"), ("0.0", "nan")])
def test_clamp_aborts_on_invalid_bounds(tmp_path: Path, low: str, high: str) -> None:
    result = run_program(
        tmp_path,
        f"""from std.math import clamp

fn main() -> None:
    let zero = 0.0
    let nan = zero / zero
    print(clamp(0, {low}, {high}))
""",
        capture_native_output=True,
    )
    assert (tmp_path / "build/program").is_file(), result.stderr
    assert result.returncode != 0
    assert "condition is false" in result.stderr
