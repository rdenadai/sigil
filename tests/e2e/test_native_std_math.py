"""Native coverage for docs/examples/02-intermediate/12b-standard-math.sl."""

import shutil
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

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


@pytest.mark.parametrize("optimize", [False, True], ids=["default", "optimized"])
def test_std_math_intrinsics(tmp_path: Path, optimize: bool) -> None:
    if optimize and shutil.which("opt") is None:
        pytest.skip("opt is required for optimized native tests")
    (tmp_path / "bridge.sl").write_text("from std.math import sqrt as root\nexport root\n")
    result = run_program(
        tmp_path,
        """import std.math as math
from bridge import root

fn main() -> Result[None, PipelineError]:
    let narrow: float32 = 16.0
    let zero: float64 = 0.0
    let negative_zero = -zero
    let infinity = float64(1) / zero
    assert(math.sqrt(x=narrow) == float64(4))
    assert(root(16) == float64(4))
    assert((16 |> root()) == float64(4))
    let callback = math.sqrt
    assert(callback(25) == float64(5))
    let squares: list[float64] = [9.0, 36.0]
    for value in transform(squares, root):
        print(value)
    assert(math.is_nan(math.sqrt(-1)))
    assert(math.sqrt(infinity) == infinity)
    assert(math.floor(-2.5) == float64(-3))
    assert(math.ceil(-2.5) == float64(-2))
    assert(math.trunc(-2.5) == float64(-2))
    assert(math.round(0.5) == zero)
    assert(math.round(1.5) == float64(2))
    assert(math.round(-2.5) == float64(-2))
    assert(math.floor(infinity) == infinity)
    assert(math.ceil(-infinity) == -infinity)
    assert(math.is_nan(math.trunc(zero / zero)))
    assert(float64(1) / math.sqrt(negative_zero) == -infinity)
    assert(float64(1) / math.floor(negative_zero) == -infinity)
    assert(float64(1) / math.ceil(-0.5) == -infinity)
    assert(float64(1) / math.trunc(-0.5) == -infinity)
    assert(float64(1) / math.round(-0.5) == -infinity)
    return Ok(None)
""",
        capture_native_output=True,
        optimize=optimize,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n6\n"


def test_std_math_in_suspending_function_and_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """import std.math as math
from std.math import sqrt

effect Input:
    fn number() -> float64:
        ...

fn compute() -> float64 & {Input}:
    return math.sqrt(x=perform Input.number())

fn main() -> None:
    let root = handle compute():
        effect Input.number() => resume sqrt(256)
    print(root)
""",
        "4\n",
    )


def test_std_math_callable_stored_at_module_scope(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """from std.math import radians, sqrt

let root = sqrt
let to_radians = radians
let alias = root

fn main() -> None:
    assert(root(16) == float64(4))
    assert(alias(25) == float64(5))
    assert(to_radians(0) == float64(0))
    let root = lambda x: float64 -> float64 => x * float64(2)
    assert(root(16) == float64(32))
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr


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
