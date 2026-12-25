"""Types of `std.numbers.linalg`: `float32` stays, and everything else becomes `float64`.

Coverage program: docs/examples/02-intermediate/38-linear-algebra.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.numbers.linalg as linalg\nfrom std.numbers.linalg import LinalgError\n\n"
PARAMETERS = (
    "m: Matrix[float64], narrow: Matrix[float32], whole: Matrix[int32], small: Matrix[int8], "
    "either: Union[Matrix[float64], Matrix[float32]]"
)


@pytest.mark.parametrize(
    ("kind", "line"),
    [
        ("Result[Matrix[float64], LinalgError]", "linalg.solve(a=m, b=m)"),
        ("Result[Matrix[float32], LinalgError]", "linalg.solve(narrow, b=narrow)"),
        ("Result[Matrix[float64], LinalgError]", "linalg.solve(narrow, m)"),
        ("Result[Matrix[float64], LinalgError]", "linalg.solve(whole, narrow)"),
        ("Result[Matrix[float32], LinalgError]", "linalg.least_squares(b=narrow, a=narrow)"),
        ("Result[Matrix[float64], LinalgError]", "linalg.least_squares(small, whole)"),
        ("Result[Matrix[float32], LinalgError]", "linalg.inverse(a=narrow)"),
        ("Result[Matrix[float64], LinalgError]", "linalg.inverse(m![[1, 2], [3, 4]])"),
        ("Result[Union[Matrix[float64], Matrix[float32]], LinalgError]", "linalg.inverse(either)"),
        ("float64", "linalg.determinant(a=narrow)"),
        ("int64", "linalg.rank(a=small)"),
        ("float64", "linalg.norm(a=whole)"),
    ],
)
def test_the_result_has_the_elements_of_the_arguments(tmp_path: Path, kind: str, line: str) -> None:
    analyze(
        tmp_path, f"{IMPORTS}fn use({PARAMETERS}) -> {kind}:\n    return {line}\n\nfn main() -> None:\n    print(1)\n"
    )


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("linalg.norm([3.0, 4.0])", "Argument 1 expects"),
        ("linalg.inverse(large)", "Argument 1 expects"),
        ("linalg.determinant(flags)", "Argument 1 expects"),
        ("linalg.solved(m![[1.0]], m![1.0], 0.0)", "solved"),
        ("linalg.inverse(m![[1.0]]).shape()", "has no members"),
    ],
)
def test_wrong_uses_are_errors(tmp_path: Path, line: str, message: str) -> None:
    source = (
        f"{IMPORTS}fn use(large: Matrix[int64], flags: Matrix[bool]) -> None:\n    print({line})\n\n"
        "fn main() -> None:\n    print(1)\n"
    )
    assert message in errors(tmp_path, source)


def test_the_error_goes_through_try(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        f"{IMPORTS}fn main() -> Result[None, Error]:\n    let x: Matrix[float64] = try linalg.solve(m![[2]], m![1])\n"
        "    let y: Matrix[float64] = try linalg.inverse(m![[2]])\n    print(y.matmul(x))\n    return Ok(None)\n",
    )
