"""Types of `std.numbers.stats`, and the numbers that it refuses.

Coverage program: docs/examples/02-intermediate/36-statistics.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.numbers.stats as stats\nfrom std.numbers.stats import Distance, Summary\n\n"


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        f"{IMPORTS}fn every(x: list[float64], y: Matrix[float64]) -> None:\n"
        "    let one: list[float64] = [stats.mean(values=x), stats.median(values=y), stats.quantile(values=x, part=1)]\n"
        "    let two: float64 = stats.variance(values=x, sample=true) + stats.deviation(values=y, sample=true)\n"
        "    let three: float64 = stats.covariance(x=x, y=y, sample=true) + stats.correlation(x=y, y=x)\n"
        "    let four: float64 = stats.distance(a=x, b=y, kind=Distance.Hamming)\n"
        "    let five: Matrix[float64] = stats.distances(a=y, b=y, kind=Distance.Cosine)\n"
        "    let found: Summary = stats.describe(values=x)\n"
        "    let count: int64 = found.count\n"
        "    let rest = [found.mean, found.deviation, found.min, found.q1, found.median, found.q3, found.max]\n"
        "    let last: float64 = rest.get(0)\n"
        "\nfn main() -> None:\n    print(1)\n",
    )


@pytest.mark.parametrize(
    "line", ["stats.mean(counts)", "counts |> stats.median", "stats.distance([1.0], b=counts)", "stats.mean([size, 2])"]
)
def test_a_list_of_int64_is_refused(tmp_path: Path, line: str) -> None:
    source = (
        f"{IMPORTS}fn main() -> None:\n    let size: int64 = 1\n    let counts: list[int64] = [1]\n    print({line})\n"
    )
    assert "computes in float64, which does not hold every int64" in errors(tmp_path, source)


def test_a_converted_list_of_int64_is_taken(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        f"{IMPORTS}fn main() -> None:\n    let counts: list[int64] = [1]\n"
        "    let numbers: list[float64] = counts\n    print(stats.mean(numbers))\n    print(stats.mean([1, 2]))\n",
    )


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("stats.distances([1.0], [1.0])", "Argument 1 expects"),
        ("stats.distance([1.0], [1.0], 'cosine')", "Distance"),
        ("stats.mean(['a'])", "Argument 1 expects"),
        ("stats.quantile([1.0], 1.5)", "requires 0.0 <= part <= 1.0"),
        ("stats.size([1.0])", "size"),
    ],
)
def test_wrong_uses_are_errors(tmp_path: Path, line: str, message: str) -> None:
    assert message in errors(tmp_path, f"{IMPORTS}fn main() -> None:\n    let value = {line}\n")
