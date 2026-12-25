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
    (tmp_path / "bridge.sl").write_text("from std.numbers.math import clamp\nexport clamp\n")
    result = run_program(
        tmp_path,
        """import math
import std.numbers.math as m
import std.numbers.math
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
    assert(std.numbers.math.TAU == float64(2) * m.PI)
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
    (tmp_path / "bridge.sl").write_text("from std.numbers.math import sqrt as root\nexport root\n")
    result = run_program(
        tmp_path,
        """import std.numbers.math as math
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


# Results of the C library can differ in the last digits, so they are compared with a tolerance.
_KNOWN_VALUES = [
    ("cbrt(-27)", "-3.0"),
    ("hypot(3, 4)", "5.0"),
    ("hypot(1e300, 1e300) / 1e300", "sqrt(2)"),
    ("pow(2, 10)", "1024.0"),
    ("exp(1)", "E"),
    ("log(E)", "1.0"),
    ("log2(8)", "3.0"),
    ("log10(1000)", "3.0"),
    ("sin(PI / 2)", "1.0"),
    ("cos(PI)", "-1.0"),
    ("tan(PI / 4)", "1.0"),
    ("asin(1)", "PI / 2"),
    ("acos(-1)", "PI"),
    ("atan(1)", "PI / 4"),
    ("atan2(1, -1)", "3.0 * PI / 4"),
    ("atan2(-1, -1)", "-3.0 * PI / 4"),
]

_ONE_ARGUMENT = "sqrt cbrt floor ceil trunc round exp log log2 log10 sin cos tan asin acos atan".split()

_SPECIAL_VALUES = [
    *(f"is_nan({name}(nan))" for name in _ONE_ARGUMENT),
    *(f"is_nan({name}(-1))" for name in ("sqrt", "log")),
    *(f"is_nan({name}(2))" for name in ("asin", "acos")),
    *(f"{name}(zero) == -infinity" for name in ("log", "log2", "log10")),
    "exp(1000) == infinity",
    *(f"is_nan({name}({sign}infinity))" for name in ("sin", "cos", "tan") for sign in ("", "-")),
    *(
        f"{name}({sign}infinity) == {sign}infinity"
        for name in ("floor", "ceil", "trunc", "round")
        for sign in ("", "-")
    ),
    "pow(3, 0) == 1.0",
    "pow(nan, 0) == 1.0",
    "is_nan(pow(-8, 1.0 / 3.0))",
    "atan2(0, 0) == zero",
]


@pytest.mark.parametrize("optimize", [False, True], ids=["default", "optimized"])
def test_std_math_c_library_values(tmp_path: Path, optimize: bool) -> None:
    if optimize and shutil.which("opt") is None:
        pytest.skip("opt is required for optimized native tests")
    checks = [f"    assert(near({call}, {expected}))" for call, expected in _KNOWN_VALUES]
    checks += [f"    assert({check})" for check in _SPECIAL_VALUES]
    result = run_program(
        tmp_path,
        "from std.numbers.math import "
        + ", ".join(sorted({*_ONE_ARGUMENT, "hypot", "pow", "atan2", "is_nan", "PI", "E"}))
        + """

fn near(actual: float64, expected: float64) -> bool:
    return abs(actual - expected) <= 1e-12 * max(float64(1), abs(expected))

fn main() -> None:
    let zero: float64 = 0.0
    let nan = zero / zero
    let infinity = 1.0 / zero
"""
        + "\n".join(checks)
        + "\n    print(true)\n",
        capture_native_output=True,
        optimize=optimize,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_std_math_c_library_functions_are_ordinary_functions(tmp_path: Path) -> None:
    (tmp_path / "bridge.sl").write_text("from std.numbers.math import atan2 as angle\nexport angle\n")
    result = run_program(
        tmp_path,
        """import std.numbers.math as math
from std.numbers.math import hypot
from bridge import angle

fn main() -> Result[None, PipelineError]:
    assert(math.atan2(x=-1, y=0) == math.PI)
    assert(angle(x=1, y=0) == 0.0)
    assert((3.0 |> hypot(4)) == 5.0)
    let callback = math.cbrt
    assert(callback(-8) == -2.0)
    let roots: list[float64] = [1.0, 1000.0]
    for value in transform(roots, math.log10):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n3\n"


def test_user_functions_named_like_c_symbols_do_not_collide(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """import std.numbers.math as math

fn atan2(value: int32) -> int32:
    return value + 1

fn sin(value: int32) -> int32:
    return value * 2

fn pow(value: int32) -> int32:
    return value * 3

fn main() -> None:
    let base: float64 = 2.0
    print(atan2(1))
    print(sin(1))
    print(pow(1))
    print(math.atan2(0, -1) == math.PI)
    print(math.sin(0))
    print(math.pow(2, 10))
    print(base ** 3.0)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n2\n3\ntrue\n0\n1024\n8\n"


def test_std_math_in_suspending_function_and_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """import std.numbers.math as math
from std.numbers.math import sqrt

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
        """from std.numbers.math import radians, sqrt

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
        f"""from std.numbers.math import clamp

fn main() -> None:
    let zero = 0.0
    let nan = zero / zero
    print(clamp(0, {low}, {high}))
""",
        capture_native_output=True,
    )
    assert (tmp_path / "build/program").is_file(), result.stderr
    assert result.returncode != 0
    assert "assertion failed: assert(low <= high)\n  --> <std>/numbers/math.sl:17:5" in result.stderr


@pytest.mark.parametrize("optimize", [False, True], ids=["default", "optimized"])
def test_infinity_and_nan(tmp_path: Path, optimize: bool) -> None:
    if optimize and shutil.which("opt") is None:
        pytest.skip("opt is required for optimized native tests")
    result = run_program(
        tmp_path,
        """import std.numbers.math as math
from std.numbers.math import INFINITY, NAN

const LOWEST: float64 = -INFINITY
const KNOWN: float64 = comptime math.INFINITY

fn limit(most: float64 = INFINITY) -> float64:
    return most

fn main() -> None:
    let zero: float64 = 0.0
    print(math.INFINITY)
    print(math.NAN)
    print(LOWEST)
    assert(INFINITY == 1.0 / zero and LOWEST == -1.0 / zero and KNOWN == INFINITY and limit() == INFINITY)
    assert(LOWEST < -1.7976931348623157e308 and 1.7976931348623157e308 < INFINITY)
    assert(NAN != NAN and math.is_nan(NAN) and not math.is_nan(INFINITY))
    assert(not math.is_finite(NAN) and not math.is_finite(INFINITY))
    print(min(INFINITY, float64(3)))
""",
        capture_native_output=True,
        optimize=optimize,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "inf\nnan\n-inf\n3\n"
