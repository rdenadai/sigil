"""Native behaviour of `std.numbers.stats`, compared with exact fractions in Python, in a plain build and under AddressSanitizer.

Coverage program: docs/examples/02-intermediate/36-statistics.sl.
"""

from __future__ import annotations

import math
import random
import struct
from fractions import Fraction
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, asan_binary, run_asan_binary, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# Each line of the input is one row of values, as the bytes of its numbers. Two lines belong together.
CALLS = """import std.formats.binary as binary
import std.formats.encoding as encoding
import std.files.io as io
import std.numbers.stats as stats
from std.numbers.stats import Distance

fn values_of(line: string) -> Result[list[float64], Error]:
    let data = binary.Reader(try encoding.from_hex(line))
    let values: list[float64] = []
    loop data.left() > 0:
        values.append(try data.float(8))
    return Ok(values)

fn show(value: float64) -> None:
    let out = binary.Writer()
    out.float(value, 8)
    print(encoding.hex(out.to_bytes()))

fn main() -> Result[None, Error]:
    let kinds = [Distance.Euclidean, Distance.Manhattan, Distance.Chebyshev, Distance.Cosine, Distance.Hamming]
    let before: list[float64] = []
    for line in io.stdin().lines():
        let x = try values_of(line)
        if before.len() == 0:
            before := x
            continue
        show(stats.mean(x))
        show(stats.variance(x))
        show(stats.deviation(x))
        show(stats.variance(x, sample=true))
        show(stats.deviation(x, sample=true))
        show(stats.covariance(x, before))
        show(stats.covariance(x, before, sample=true))
        show(stats.correlation(x, before))
        show(stats.median(x))
        for part in 0..11:
            show(stats.quantile(x, float64(part) / 10.0))
        for kind in kinds:
            show(stats.distance(x, before, kind))
        before := []
    return Ok(None)
"""


def nearest(value: Fraction) -> float:
    try:
        return float(value)
    except OverflowError:
        return math.inf if value > 0 else -math.inf


def root(value: Fraction) -> float:
    """The square root, also of a fraction that no float holds."""
    half = (value.numerator.bit_length() - value.denominator.bit_length()) // 2
    return nearest(Fraction(math.sqrt(value / Fraction(4) ** half)) * Fraction(2) ** half)


def answers(x: list[Fraction], y: list[Fraction]) -> list[float]:
    """What the program shows for two rows, in its order."""
    count = len(x)
    middle, other = sum(x) / count, sum(y) / count
    squares = sum((value - middle) ** 2 for value in x)
    others = sum((value - other) ** 2 for value in y)
    products = sum((a - middle) * (b - other) for a, b in zip(x, y, strict=True))
    alone = count - 1
    found = [
        nearest(middle),
        nearest(squares / count),
        root(squares / count),
        nearest(squares / alone),
        root(squares / alone),
        nearest(products / count),
        nearest(products / alone),
        root(products**2 / (squares * others)) * (1 if products > 0 else -1) if squares and others else math.nan,
    ]
    line = sorted(x)
    for part in [Fraction(1, 2), *(Fraction(step, 10) for step in range(11))]:
        place = part * (count - 1)
        below = int(place)
        found.append(nearest(line[below] + (line[min(below + 1, count - 1)] - line[below]) * (place - below)))
    steps = [abs(a - b) for a, b in zip(x, y, strict=True)]
    dot, left, right = (sum(a * b for a, b in zip(*pair, strict=True)) for pair in ((x, y), (x, x), (y, y)))
    cosine = root(dot**2 / (left * right)) * (1 if dot > 0 else -1) if left and right else math.nan
    return [
        *found,
        root(Fraction(sum(step * step for step in steps))),
        nearest(Fraction(sum(steps))),
        nearest(max(steps)),
        1 - cosine,
        float(sum(step != 0 for step in steps)),
    ]


def test_every_result_against_exact_numbers(tmp_path: Path) -> None:
    generator = random.Random(87)
    pairs: list[tuple[list[float], list[float]]] = [
        ([1.0, 2.0, 3.0], [3.0, 3.0, 3.0]),
        ([0.1, 0.1, 0.1], [0.0, 0.0, 0.0]),
        ([1e16, 1.0, -1e16, 1.0], [1.0, 2.0, 3.0, 4.0]),
        ([1.7e308, 1.7e308, -1.7e308], [1.0, 1.0, -1.0]),
    ]
    for size in (2, 3, 4, 5, 10, 11, 100):
        for scale in (1.0, 1e-300, 1e150, 1e300):
            pairs.append(
                (
                    [generator.uniform(-1, 1) * scale for _ in range(size)],
                    [generator.uniform(-1, 1) * scale for _ in range(size)],
                )
            )
        start = 1e9
        pairs.append(([start + generator.random() for _ in range(size)], [generator.gauss() for _ in range(size)]))
        pairs.append(
            (
                [float(generator.randint(-3, 3)) for _ in range(size)],
                [float(generator.randint(-3, 3)) for _ in range(size)],
            )
        )
    # The program keeps the first line of a pair, and answers for the second one.
    lines = [struct.pack(f">{len(row)}d", *row).hex() for x, y in pairs for row in (y, x)]
    given = "\n".join(lines) + "\n"
    result = run_program(tmp_path, CALLS, capture_native_output=True, input_data=given)
    assert result.returncode == 0, result.stderr
    shown = [struct.unpack(">d", bytes.fromhex(line))[0] for line in result.stdout.splitlines()]
    wanted: list[float] = []
    room: list[float] = []
    for x, y in pairs:
        found = answers([Fraction(value) for value in x], [Fraction(value) for value in y])
        # A result near zero is as good as the numbers it comes from.
        largest = max(map(abs, x))
        other = max(map(abs, y))
        products = min(largest * other, 1e308)
        squares = min(largest * largest, 1e308)
        wanted += found
        room += [largest, squares, largest, squares, largest, products, products, 1.0]
        room += [largest] * 12 + [0.0, 0.0, 0.0, 1.0, 0.0]
    assert len(shown) == len(wanted)
    for index, (value, answer, near) in enumerate(zip(shown, wanted, room, strict=True)):
        if math.isnan(answer) or math.isinf(answer):
            assert repr(value) == repr(answer), (pairs[index // 25], index % 25)
            continue
        assert math.isclose(value, answer, rel_tol=1e-14, abs_tol=max(near * 1e-15, 5e-324)), (
            pairs[index // 25],
            index % 25,
            value,
            answer,
        )
    checked = run_asan_binary(asan_binary(tmp_path, tmp_path / "build/program.ll"), input_data=given)
    assert (checked.returncode, checked.stdout) == (0, result.stdout), checked.stderr


def test_matrices_of_each_type_and_shape(tmp_path: Path) -> None:
    source = """import std.numbers.matrix as matrix
import std.numbers.stats as stats
from std.numbers.stats import Distance

fn main() -> None:
    let whole: Matrix[int32] = m![[1, 2], [3, 10]]
    let small: Matrix[int8] = m![[1, 2], [3, 10]]
    let narrow: Matrix[float32] = m![[1, 2], [3, 10]]
    print(`{stats.mean(whole)} {stats.mean(small)} {stats.mean(narrow)} {stats.mean(m![[1, 2], [3, 10]])}`)
    print(`{stats.median(whole)} {stats.quantile(small, 0.25)} {stats.variance(narrow)}`)
    print(stats.mean(matrix.scalar(3.0)))
    print(stats.describe(whole))
    print(stats.distance(whole, [1, 2, 3, 4]))
    print(stats.distances(whole, small, Distance.Manhattan))
    print(stats.distances(narrow, m![[0, 1]]))
    print(stats.distances(narrow, m![[0, 1]], kind=Distance.Cosine).shape())
    print(stats.distances(matrix.zeros([0, 2]), whole).shape())
    print(whole)
"""
    expected = """4 4 4 4
2.5 1.75 12.5
3
Summary { count: 4, mean: 4, deviation: 3.5355339059327378, min: 1, q1: 1.75, median: 2.5, q3: 4.75, max: 10 }
6
[[0, 10],
 [10, 0]]
[[1.4142135623730951],
 [9.486832980505138]]
[2, 1]
[0, 2]
[[1, 2],
 [3, 10]]
"""
    run_with_asan(tmp_path, source, expected)


def test_a_nan_and_infinity(tmp_path: Path) -> None:
    source = """import std.numbers.stats as stats
from std.numbers.stats import Distance

fn main() -> None:
    let zero = 0.0
    let nan: float64 = zero / zero
    let infinity: float64 = 1.0 / zero
    let row = [1.0, nan, 3.0]
    print(`{stats.mean(row)} {stats.median(row)} {stats.quantile(row, 0)} {stats.variance(row)}`)
    print(`{stats.covariance(row, [1, 2, 3])} {stats.correlation([1, 2, 3], row)}`)
    print(stats.describe(row))
    for kind in [Distance.Euclidean, Distance.Manhattan, Distance.Chebyshev, Distance.Cosine, Distance.Hamming]:
        print(`{kind} {stats.distance(row, [5, 1, 3], kind)} {stats.distance([infinity, 1], [1, 1], kind)}`)
    let high = [1.0, infinity]
    print(`{stats.mean(high)} {stats.median(high)} {stats.median([infinity, infinity])}`)
    print(stats.distance([0, 0], [1, 2], Distance.Cosine))
"""
    expected = """nan nan nan nan
nan nan
Summary { count: 3, mean: nan, deviation: nan, min: nan, q1: nan, median: nan, q3: nan, max: nan }
Euclidean nan inf
Manhattan nan inf
Chebyshev nan inf
Cosine nan nan
Hamming nan 1
inf inf inf
nan
"""
    run_with_asan(tmp_path, source, expected)


@pytest.mark.parametrize(
    ("line", "contract"),
    [
        ("stats.mean(empty)", "size(values) > 0"),
        ("stats.median(empty)", "size(values) > 0"),
        ("stats.describe(empty)", "size(values) > 0"),
        ("stats.variance(one, sample=true)", "not sample or size(values) > 1"),
        ("stats.covariance(one, [1, 2])", "size(x) == size(y)"),
        ("stats.distance(one, [1, 2])", "size(a) == size(b)"),
        ("stats.distance(empty, empty)", "size(a) > 0"),
        ("stats.distances(m![[1, 2]], m![[1]])", "columns(a) == columns(b)"),
        ("stats.distances(m![1, 2], m![1, 2])", "columns(a) > 0"),
    ],
)
def test_a_mistake_in_the_call_ends_the_program(tmp_path: Path, line: str, contract: str) -> None:
    source = (
        "import std.numbers.stats as stats\n\nfn main() -> None:\n    let empty: list[float64] = []\n"
        f"    let one = [1.0]\n    print({line})\n    print(empty.len() + one.len())\n"
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert f"contract violated: requires {contract}\n" in result.stderr
    assert "caller: program.sl:6" in result.stderr


def test_in_classes_generics_tasks_and_constants(tmp_path: Path) -> None:
    source = """import std.numbers.stats as stats
from std.numbers.stats import Distance, Summary

class Log:
    pub times: list[float64] = []

    pub fn summary(self) -> Summary:
        return stats.describe(self.times)

class Named(Log):
    pub fn far(self, kind: Distance = Distance.Hamming) -> float64:
        return stats.distance(self.times, [1, 2], kind)

fn middle[T](items: list[T], number: Callable[T, float64]) -> float64:
    let found: list[float64] = []
    for item in items:
        found.append(number(item))
    return stats.median(found)

fn half() -> float64:
    return stats.median([1.0, 2.0])

const HALF = comptime(half())

async fn later(values: list[float64]) -> float64:
    return stats.mean(values)

async fn main() -> None:
    let log = Named()
    log.times.append(1.0)
    log.times.append(3.0)
    print(log.summary().q1)
    print(`{log.far()} {log.far(Distance.Chebyshev)} {await later([1, 2, 6])}`)
    print(middle(['a', 'bbb', 'cc'], lambda word => float64(word.len())))
    let chosen = stats.deviation
    print(`{HALF} {chosen([1, 3], true)}`)
    print([1, 2, 3] |> stats.quantile(0.5))
"""
    run_with_asan(tmp_path, source, "1.5\n1 1 3\n2\n1.5 1.4142135623730951\n2\n")


def test_describe_reuses_one_ordering_with_bitwise_identical_quartiles(tmp_path: Path) -> None:
    source = (
        CALLS.split("fn main()")[0]
        + """fn main() -> Result[None, Error]:
    for line in io.stdin().lines():
        let x = try values_of(line)
        let result = stats.describe(x)
        show(result.q1)
        show(stats.quantile(x, 0.25))
        show(result.median)
        show(stats.median(x))
        show(result.q3)
        show(stats.quantile(x, 0.75))
        for item in x:
            show(item)
    return Ok(None)
"""
    )
    rows = [
        [-0.0],
        [0.0, -0.0, -0.0, 0.0],
        [3.0, -1.0, 3.0, 3.0, 1.0],
        [-1.79e308, 1.79e308],
        [math.inf, math.inf],
        [math.inf, -math.inf],
        [math.nan, 1.0, struct.unpack(">d", bytes.fromhex("7ff8000000000012"))[0]],
    ]
    encoded = [struct.pack(f">{len(row)}d", *row).hex() for row in rows]
    given = "\n".join(encoded) + "\n"
    result = run_program(tmp_path, source, capture_native_output=True, input_data=given)
    assert result.returncode == 0, result.stderr
    lines = iter(result.stdout.splitlines())
    for row, original in zip(rows, encoded, strict=True):
        for _ in range(3):
            assert next(lines) == next(lines)
        assert "".join(next(lines) for _ in row) == original
    assert not list(lines)
    ir = (tmp_path / "build/program.ll").read_text()
    assert sum("call " in line and "sigil_matrix_sort(" in line.replace('"', "") for line in ir.splitlines()) == 1


def test_describe_preserves_the_input_and_rejects_empty_matrices(tmp_path: Path) -> None:
    source = """import std.numbers.stats as stats
import std.numbers.matrix as matrix

fn main() -> None:
    let x = m![[3, 1], [2, 4]]
    assert stats.describe(x).median == 2.5
    assert x.get([0, 0]) == 3 and x.get([0, 1]) == 1 and x.get([1, 0]) == 2 and x.get([1, 1]) == 4
    print(stats.describe(matrix.zeros([2, 0])))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "contract violated: requires size(values) > 0" in result.stderr
