"""Native behaviour of `std.numbers.cluster`, compared with a simple version in Python, in a plain build and with ASan.

Coverage program: docs/examples/02-intermediate/39-clusters.sl.
"""

from __future__ import annotations

import math
import random
import subprocess
from collections.abc import Callable
from itertools import product
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan_binary, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

type Rows = list[list[float]]

READ = """import std.numbers.cluster as cluster
import std.numbers.matrix as matrix
from std.numbers.stats import Distance

fn points_of(height: int64, width: int64) -> Matrix[float64]:
    let points: Matrix[float64] = matrix.zeros([height, width])
    for row in 0..height:
        for column in 0..width:
            points.set([row, column], float64(input()))
    return points

"""
NEAREST = f"""{READ}fn main() -> None:
    for _ in 0..int64(input()):
        let height = int64(input())
        let points = points_of(height, int64(input()))
        let to = points_of(1, points.shape().get(1))
        for kind in [Distance.Euclidean, Distance.Manhattan, Distance.Chebyshev, Distance.Cosine, Distance.Hamming]:
            for found in cluster.nearest(points, to, height, kind):
                print(`{{found.row}} {{found.distance}}`)
"""
KMEANS = f"""{READ}fn main() -> None:
    for _ in 0..int64(input()):
        let height = int64(input())
        let points = points_of(height, int64(input()))
        let count = int64(input())
        let rounds = int64(input())
        for seed in 0..int64(input()):
            let groups = cluster.kmeans(points, count, seed, rounds)
            for label in groups.labels:
                print(label)
            for row in 0..count:
                for column in 0..points.shape().get(1):
                    print(groups.centers.get([row, column]))
            print(groups.spread)
            print(groups.finished)
            for row in 0..height:
                let point: list[float64] = []
                for column in 0..points.shape().get(1):
                    point.append(points.get([row, column]))
                print(groups.label(point))
"""


def outputs(tmp_path: Path, source: str, *numbers: object) -> list[str]:
    """The lines of a program in a plain build, which are the same under AddressSanitizer."""
    data = "".join(f"{number}\n" for number in numbers)
    plain, checked = binaries(tmp_path, source)
    found = subprocess.run([plain], input=data, capture_output=True, text=True, timeout=120, check=False)
    assert found.returncode == 0, found.stderr
    assert run_asan_binary(checked, input_data=data).stdout == found.stdout
    return found.stdout.splitlines()


def cosine(a: list[float], b: list[float]) -> float:
    return 1 - math.sumprod(a, b) / math.sqrt(math.sumprod(a, a) * math.sumprod(b, b))


KINDS: list[Callable[[list[float], list[float]], float]] = [
    math.dist,
    lambda a, b: math.fsum(abs(x - y) for x, y in zip(a, b, strict=True)),
    lambda a, b: max(abs(x - y) for x, y in zip(a, b, strict=True)),
    cosine,
    lambda a, b: sum(x != y for x, y in zip(a, b, strict=True)),
]


def test_nearest_against_a_sorted_list(tmp_path: Path) -> None:
    generator = random.Random(90)
    cases: list[tuple[Rows, list[float]]] = []
    for height, width in product((1, 2, 7, 40), (1, 3)):
        # Few different numbers, so many rows are equally near
        cases.append(([[generator.randint(1, 3) for _ in range(width)] for _ in range(height)], [2] * width))
        cases.append(([[generator.uniform(-9, 9) for _ in range(width)] for _ in range(height)], [1.5] * width))
    numbers = [len(cases)]
    for rows, to in cases:
        numbers += [len(rows), len(to), *(number for row in [*rows, to] for number in row)]
    lines = iter(outputs(tmp_path, NEAREST, *numbers))
    for rows, to in cases:
        for kind in KINDS:
            wanted = [kind(row, to) for row in rows]
            pairs = [next(lines).split() for _ in rows]
            found = {int(row): float(distance) for row, distance in pairs}
            assert sorted(found) == list(range(len(rows)))
            assert [found[row] for row in range(len(rows))] == pytest.approx(wanted, rel=1e-12, abs=1e-15)
            # The nearest first, and the lower row first where they are equal
            assert list(found) == sorted(found, key=lambda row: (found[row], row))


def squared(a: list[float], b: list[float]) -> float:
    return math.fsum((x - y) ** 2 for x, y in zip(a, b, strict=True))


def numbered(labels: list[int]) -> list[int]:
    """The same groups, with numbers in the order of their first row."""
    order = list(dict.fromkeys(labels))
    return [order.index(label) for label in labels]


def spread_of(rows: Rows, labels: list[int]) -> float:
    total = 0.0
    for group in set(labels):
        members = [row for row, label in zip(rows, labels, strict=True) if label == group]
        center = [math.fsum(column) / len(members) for column in zip(*members, strict=True)]
        total += sum(squared(row, center) for row in members)
    return total


class Found:
    def __init__(self, lines: list[str], rows: Rows, count: int) -> None:
        height, width = len(rows), len(rows[0])
        self.labels = [int(line) for line in lines[:height]]
        flat = [float(line) for line in lines[height : height + count * width]]
        self.centers = [flat[start : start + width] for start in range(0, count * width, width)]
        self.spread, self.finished = float(lines[-height - 2]), lines[-height - 1] == "true"
        self.again = [int(line) for line in lines[-height:]]


def clusters(tmp_path: Path, cases: list[tuple[Rows, int, int, int]]) -> list[list[Found]]:
    """The groups of each case (points, count, rounds, seeds), for each seed."""
    numbers = [len(cases)]
    for rows, *rest in cases:
        numbers += [len(rows), len(rows[0]), *(number for row in rows for number in row), *rest]
    lines = outputs(tmp_path, KMEANS, *numbers)
    found: list[list[Found]] = []
    for rows, count, _, seeds in cases:
        size = 2 * len(rows) + count * len(rows[0]) + 2
        found.append([Found(lines[size * seed : size * (seed + 1)], rows, count) for seed in range(seeds)])
        lines = lines[size * seeds :]
    assert not lines
    return found


def check(rows: Rows, count: int, found: Found) -> None:
    """What is true for the groups of any seed."""
    assert found.labels == numbered(found.labels)
    assert set(found.labels) == set(range(count))
    size = max(abs(number) for row in rows for number in row) or 1.0
    scaled = [[number / size for number in row] for row in rows]
    for group in range(count):
        members = [row for row, label in zip(scaled, found.labels, strict=True) if label == group]
        center = [math.fsum(column) / len(members) for column in zip(*members, strict=True)]
        assert [number / size for number in found.centers[group]] == pytest.approx(center, rel=1e-13, abs=1e-14)
    # A float cannot hold the squares of very large and very small numbers.
    if 1e-150 < size < 1e150:
        assert found.spread / size / size == pytest.approx(spread_of(scaled, found.labels), rel=1e-9, abs=1e-25)


def test_groups_against_every_way_to_group(tmp_path: Path) -> None:
    generator = random.Random(377)
    cases: list[tuple[Rows, int, int, int]] = []
    for height, width in product((1, 2, 3, 6, 8), (1, 2)):
        for count in range(1, min(height, 3) + 1):
            rows = [[generator.uniform(-5, 5) for _ in range(width)] for _ in range(height)]
            cases.append((rows, count, 300, 30))
    for (rows, count, _, _), seeds in zip(cases, clusters(tmp_path, cases), strict=True):
        ways = {tuple(numbered(list(way))) for way in product(range(count), repeat=len(rows)) if len(set(way)) == count}
        best = min(spread_of(rows, list(way)) for way in ways)
        for found in seeds:
            check(rows, count, found)
            assert found.finished
            assert found.spread >= best * (1 - 1e-9) - 1e-15
            nearest = [min(range(count), key=lambda group: squared(row, found.centers[group])) for row in rows]
            assert found.labels == nearest == found.again
        # One of thirty starts finds the best groups of so few rows.
        assert min(found.spread for found in seeds) == pytest.approx(best, rel=1e-9, abs=1e-15)


def test_groups_of_equal_large_small_and_far_numbers(tmp_path: Path) -> None:
    same = [[0.1, 0.7]] * 5
    grid = [[float(x), float(y)] for x in range(4) for y in range(4)]
    huge = [[1.7e308], [1.6e308], [-1.7e308], [-1.6e308]]
    tiny = [[1e-300], [2e-300], [9e-300], [8e-300]]
    far = [[1e15 + step] for step in (0, 1, 2, 100, 101, 102)]
    cases = [
        (same, 1, 300, 5),
        (same, 3, 300, 5),
        ([*same, [9.0, 9.0]], 4, 300, 5),
        (grid, 16, 300, 5),
        (grid, 5, 300, 20),
        (grid, 5, 1, 5),
        (huge, 2, 300, 5),
        (tiny, 2, 300, 5),
        (far, 2, 300, 5),
        ([[0.0], [0.0]], 2, 300, 2),
    ]
    found = clusters(tmp_path, cases)
    for (rows, count, rounds, _), seeds in zip(cases, found, strict=True):
        for one in seeds:
            check(rows, count, one)
            assert one.finished or rounds == 1
    assert all(one.spread == 0.0 and one.centers == [[0.1, 0.7]] * 3 for one in found[1])
    assert found[0][0].again == [0] * 5
    assert all(one.labels == list(range(16)) and one.spread == 0.0 for one in found[3])
    assert not any(one.finished for one in found[5])
    for seeds, labels in ((found[6], [0, 0, 1, 1]), (found[7], [0, 0, 1, 1]), (found[8], [0, 0, 0, 1, 1, 1])):
        assert any(one.labels == labels for one in seeds)
    best = next(one for one in found[6] if one.labels == [0, 0, 1, 1])
    assert best.centers == [[pytest.approx(1.65e308)], [pytest.approx(-1.65e308)]] and best.spread == math.inf


def test_a_seed_gives_the_same_groups_in_every_build(tmp_path: Path) -> None:
    source = """import std.numbers.cluster as cluster
import std.numbers.matrix as matrix
import std.numbers.random as random

fn main() -> None:
    let rng = random.seeded(5)
    let points: Matrix[float64] = matrix.zeros([12, 2])
    for row in 0..12:
        for column in 0..2:
            points.set([row, column], rng.float())
    for seed in 0..4:
        print(cluster.kmeans(points, 4, seed).labels)
    print(cluster.kmeans(points, 4).labels == cluster.kmeans(points, 4, seed=0).labels)
"""
    expected = (
        "[0, 1, 1, 1, 0, 2, 3, 1, 1, 1, 0, 3]\n[0, 1, 1, 1, 0, 2, 3, 1, 1, 1, 0, 3]\n"
        "[0, 1, 1, 1, 0, 2, 1, 1, 1, 1, 0, 3]\n[0, 1, 1, 1, 0, 2, 3, 1, 1, 1, 0, 3]\ntrue\n"
    )
    run_with_asan(tmp_path, source, expected)
    assert run_program(tmp_path, source, optimize=True).stdout == expected


def test_every_type_of_matrix(tmp_path: Path) -> None:
    source = """import std.numbers.cluster as cluster
import std.numbers.matrix as matrix
from std.numbers.cluster import Clusters
from std.numbers.math import INFINITY
from std.numbers.stats import Distance

class Shop:
    prices: Matrix[int32]

    fn new(prices: Matrix[int32]):
        self.prices = prices

    pub fn like[T](self, thing: T, count: int64) -> tuple[T, list[int64]]:
        let found = cluster.nearest(self.prices, [2, 3], count)
        let rows: list[int64] = []
        for one in found:
            rows.append(one.row)
        return (thing, rows)

async fn grouped(points: Matrix[float64]) -> Clusters:
    return cluster.kmeans(points, 2)

async fn main() -> None:
    let whole: Matrix[int32] = m![[1, 2], [3, 4], [90, 91]]
    let half: Matrix[float32] = m![[1, 2], [3, 4], [90, 91]]
    let small: Matrix[int8] = m![[1, 2], [3, 4], [90, 91]]
    let double: Matrix[float64] = m![[1, 2], [3, 4], [90, 91]]
    print(`{cluster.kmeans(whole, 2).labels} {cluster.kmeans(half, 2).labels} {cluster.kmeans(small, 2).labels}`)
    let groups = await spawn(grouped(double))
    print(`{groups.centers} {groups.spread} {groups.finished}`)
    print(groups.label(m![80, 81]))
    print(`{groups.label([0, 0])} {groups.label(m![[99, 99]])}`)
    print(`{cluster.nearest(half, m![3, 4])} {cluster.nearest(small, m![[90, 91]])}`)
    print(Shop(whole).like('x', 2))
    print(cluster.nearest(m![[INFINITY, 0.0], [1.0, 1.0]], [0, 1], 2))
    print(cluster.nearest(m![[0.0, 2.0], [1.0, 1.0]], [0, 1], kind=Distance.Cosine))
    # A change of the matrix afterwards does not reach the groups.
    double.set([0, 0], 7)
    print(groups.centers.get([0, 0]))
"""
    expected = (
        "[0, 0, 1] [0, 0, 1] [0, 0, 1]\n[[2, 3],\n [90, 91]] 4 true\n1\n0 1\n"
        "[Neighbor { row: 1, distance: 0 }] [Neighbor { row: 2, distance: 0 }]\n(x, [0, 1])\n"
        "[Neighbor { row: 1, distance: 1 }, Neighbor { row: 0, distance: inf }]\n[Neighbor { row: 0, distance: 0 }]\n2\n"
    )
    run_with_asan(tmp_path, source, expected)


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("cluster.nearest(none, [1, 2])", "requires 1 <= count <= rows(points)"),
        ("cluster.nearest(points, [1])", "requires size(to) == columns(points)"),
        ("cluster.nearest(points, [1, 2], two + 1)", "requires 1 <= count <= rows(points)"),
        ("cluster.nearest(points.reshape([4]), [1, 2])", "requires columns(points) > 0"),
        ("cluster.kmeans(none, 1).labels", "requires 1 <= count <= rows(points)"),
        ("cluster.kmeans(points, two + 1).labels", "requires 1 <= count <= rows(points)"),
        ("cluster.kmeans(points, two - 2).labels", "requires 1 <= count <= rows(points)"),
        ("cluster.kmeans(points, 1, rounds=two - 2).labels", "requires rounds >= 1"),
        ("cluster.kmeans(points, 1).label([1])", "requires size(point) == columns(self.centers)"),
    ],
)
def test_a_mistake_in_the_call_ends_the_program(tmp_path: Path, line: str, message: str) -> None:
    result = failure(tmp_path, line)
    assert f"contract violated: {message}\n" in result
    assert "caller: program.sl:8" in result


@pytest.mark.parametrize(
    "line",
    [
        "cluster.nearest(points, [1, nan])",
        "cluster.nearest(m![[1.0, nan], [1.0, 1.0]], [1, 2])",
        "cluster.nearest(m![[0.0, 0.0], [1.0, 1.0]], [1, 2], kind=Distance.Cosine)",
        "cluster.kmeans(m![[1.0, nan], [1.0, 1.0]], 1).labels",
        "cluster.kmeans(m![[1.0, 1.0 / (nan - nan + 0.0)], [1.0, 1.0]], 1).labels",
        "cluster.kmeans(points, 1).label([1, nan])",
    ],
)
def test_a_nan_ends_the_program(tmp_path: Path, line: str) -> None:
    assert "assertion failed" in failure(tmp_path, line)


def failure(tmp_path: Path, line: str) -> str:
    source = (
        "import std.numbers.cluster as cluster\nimport std.numbers.matrix as matrix\nfrom std.numbers.math import NAN as nan\n"
        "from std.numbers.stats import Distance\n\nfn main() -> None:\n    let two = m![[1, 2], [3, 4]].shape().get(0)\n"
        f"    print({line.replace('points', 'm![[1.0, 2.0], [3.0, 4.0]]').replace('none', 'matrix.zeros([0, 2])')})\n"
        "    print(two)\n"
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == -6, result.stderr
    return result.stderr
