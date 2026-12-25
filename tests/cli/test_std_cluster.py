"""Types of `std.numbers.cluster`, and the numbers that it refuses.

Coverage program: docs/examples/02-intermediate/39-clusters.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.numbers.cluster as cluster\nfrom std.numbers.cluster import Clusters, Neighbor\nfrom std.numbers.stats import Distance\n\n"


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        f"{IMPORTS}fn every(points: Matrix[float64], to: list[float64]) -> None:\n"
        "    let near: list[Neighbor] = cluster.nearest(points=points, to=to, count=1, kind=Distance.Cosine)\n"
        "    let row: int64 = near.get(0).row\n"
        "    let distance: float64 = near.get(0).distance\n"
        "    let groups: Clusters = cluster.kmeans(points=points, count=2, seed=1, rounds=9)\n"
        "    let labels: list[int64] = groups.labels\n"
        "    let centers: Matrix[float64] = groups.centers\n"
        "    let spread: float64 = groups.spread\n"
        "    let finished: bool = groups.finished\n"
        "    let label: int64 = groups.label(point=to)\n"
        "\nfn main() -> None:\n    print(1)\n",
    )


@pytest.mark.parametrize(
    "line", ["cluster.nearest(points, counts)", "groups.label(counts)", "groups.label(point=counts)"]
)
def test_a_list_of_int64_is_refused(tmp_path: Path, line: str) -> None:
    source = (
        f"{IMPORTS}fn main() -> None:\n    let counts: list[int64] = [1]\n    let points = m![[1.0], [2.0]]\n"
        f"    let groups = cluster.kmeans(points, 2)\n    print({line})\n"
    )
    assert "computes in float64, which does not hold every int64" in errors(tmp_path, source)


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("cluster.nearest([1.0], [1.0])", "Argument 1 expects"),
        ("cluster.nearest(m![[1.0]], [1.0], kind='cosine')", "Distance"),
        ("cluster.nearest(m![[1.0]], [1.0], count=0)", "requires 1 <= count <= rows(points)"),
        ("cluster.kmeans(m![[1.0]], 1, rounds=0)", "requires rounds >= 1"),
        ("cluster.rows(m![[1.0]])", "rows"),
    ],
)
def test_wrong_uses_are_errors(tmp_path: Path, line: str, message: str) -> None:
    assert message in errors(tmp_path, f"{IMPORTS}fn main() -> None:\n    let value = {line}\n")
