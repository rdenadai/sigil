"""Types of `std.numbers.series`: a call gives back the kind of value that it was given.

Coverage program: docs/examples/02-intermediate/40-series.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.numbers.series as series\nfrom std.numbers.series import Outside, Overlap\n\n"
PARAMETERS = (
    "x: list[float64], m: Matrix[float64], whole: Matrix[int32], n: int32, "
    "either: Union[list[float64], Matrix[float64]]"
)


@pytest.mark.parametrize(
    ("kind", "line"),
    [
        ("float64", "series.interpolate(x=x, y=m, at=2.5, outside=Outside.Nearest)"),
        ("float64", "series.interpolate(x, whole, n)"),
        ("list[float64]", "series.interpolate(m, m, x)"),
        ("Matrix[float64]", "series.interpolate(x, x, whole)"),
        ("float64", "series.integrate(y=x, x=m)"),
        ("float64", "series.integrate(whole, step=0.5)"),
        ("list[float64]", "series.differences(values=[1, 2])"),
        ("Matrix[float64]", "series.differences(series.differences(whole))"),
        ("list[float64]", "series.moving_average(window=2, values=x)"),
        ("Matrix[float64]", "series.moving_average(m, 2)"),
        ("list[float64]", "series.convolve(x, m, overlap=Overlap.Same)"),
        ("Matrix[float64]", "series.convolve(m, x, overlap=Overlap.Valid)"),
        ("list[float64]", "series.correlate(x, pattern=m)"),
        ("Matrix[float64]", "series.correlate(m, x, Overlap.Full)"),
        ("Union[list[float64], Matrix[float64]]", "series.differences(either)"),
        ("Union[float64, list[float64], Matrix[float64]]", "series.interpolate(x, x, either)"),
    ],
)
def test_the_result_is_of_the_kind_of_the_argument(tmp_path: Path, kind: str, line: str) -> None:
    analyze(
        tmp_path, f"{IMPORTS}fn use({PARAMETERS}) -> {kind}:\n    return {line}\n\nfn main() -> None:\n    print(1)\n"
    )


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("let found: Matrix[float64] = series.differences([1.0])", "Cannot assign list[float64] to Matrix[float64]"),
        ("let found: list[float64] = series.interpolate([1.0], [1.0], 1.0)", "Cannot assign float64 to list[float64]"),
        ("series.differences(counts)", "computes in float64, which does not hold every int64"),
        ("series.interpolate([1.0], [1.0], counts)", "computes in float64, which does not hold every int64"),
        ("series.convolve([1.0], [1.0], 'same')", "Overlap"),
        ("series.interpolate([1.0], [1.0], 1.0, 'nearest')", "Outside"),
        ("series.integrate([1.0], 'a')", "Argument 2 expects"),
        ("series.spread([1.0], [1.0], Overlap.Full)", "spread"),
    ],
)
def test_wrong_uses_are_errors(tmp_path: Path, line: str, message: str) -> None:
    source = f"{IMPORTS}fn main() -> None:\n    let counts: list[int64] = [1]\n    {line}\n    print(counts)\n"
    assert message in errors(tmp_path, source)
