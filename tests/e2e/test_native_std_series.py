"""Native behaviour of `std.numbers.series`, compared with exact fractions in Python, in a plain build and under
AddressSanitizer.

Coverage program: docs/examples/02-intermediate/40-series.sl.
"""

from __future__ import annotations

import bisect
import random
import struct
from fractions import Fraction
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, asan_binary, run_asan_binary, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# Four lines of the input belong together: x, y, places, and a kernel, each as the bytes of its numbers.
CALLS = """import std.formats.binary as binary
import std.formats.encoding as encoding
import std.files.io as io
import std.numbers.series as series
from std.numbers.series import Outside, Overlap

fn values_of(line: string) -> Result[list[float64], Error]:
    let data = binary.Reader(try encoding.from_hex(line))
    let values: list[float64] = []
    loop data.left() > 0:
        values.append(try data.float(8))
    return Ok(values)

fn show(values: list[float64]) -> None:
    let out = binary.Writer()
    for value in values:
        out.float(value, 8)
    print(encoding.hex(out.to_bytes()))

fn main() -> Result[None, Error]:
    let rows: list[list[float64]] = []
    for line in io.stdin().lines():
        rows.append(try values_of(line))
        if rows.len() < 4:
            continue
        let x = rows.get(0)
        let y = rows.get(1)
        let kernel = rows.get(3)
        show(series.interpolate(x, y, rows.get(2), Outside.Nearest))
        show([series.integrate(y, x), series.integrate(y), series.integrate(y, step=0.25)])
        show(series.differences(y))
        for window in 1..=y.len():
            show(series.moving_average(y, window))
        for overlap in [Overlap.Full, Overlap.Same]:
            show(series.convolve(y, kernel, overlap))
            show(series.correlate(y, kernel, overlap))
        if kernel.len() <= y.len():
            show(series.convolve(y, kernel, Overlap.Valid))
            show(series.correlate(y, kernel, Overlap.Valid))
        rows := []
    return Ok(None)
"""


def on_line(x: list[Fraction], y: list[Fraction], place: Fraction) -> Fraction:
    if place <= x[0]:
        return y[0]
    if place >= x[-1]:
        return y[-1]
    after = bisect.bisect_right(x, place)
    part = (place - x[after - 1]) / (x[after] - x[after - 1])
    return y[after - 1] * (1 - part) + y[after] * part


def spread(values: list[Fraction], kernel: list[Fraction]) -> list[Fraction]:
    found = [Fraction(0)] * (len(values) + len(kernel) - 1)
    for index, value in enumerate(values):
        for offset, weight in enumerate(kernel):
            found[index + offset] += value * weight
    return found


def answers(
    x: list[Fraction], y: list[Fraction], places: list[Fraction], kernel: list[Fraction]
) -> list[list[Fraction]]:
    """What the program shows for four rows, in its order."""
    count, reach = len(y), len(kernel)
    middles = [(low + high) / 2 for low, high in zip(y, y[1:], strict=False)]
    area = sum((width * middle for width, middle in zip(steps(x), middles, strict=True)), Fraction(0))
    flat = sum(middles, Fraction(0))
    found = [[on_line(x, y, place) for place in places], [area, flat, flat / 4], steps(y)]
    for window in range(1, count + 1):
        found.append([sum(y[start : start + window]) / window for start in range(count - window + 1)])
    full = [spread(y, kernel), spread(y, kernel[::-1])]
    found.extend(full)
    found.extend(row[(reach - 1) // 2 :][:count] for row in full)
    if reach <= count:
        found.extend(row[reach - 1 : count] for row in full)
    return found


def steps(values: list[Fraction]) -> list[Fraction]:
    return [high - low for low, high in zip(values, values[1:], strict=False)]


def test_every_result_against_exact_numbers(tmp_path: Path) -> None:
    generator = random.Random(88)
    groups: list[list[list[float]]] = [[[0.0, 10.0, 20.0], [0.0, 100.0, 50.0], [2.5, -1.0, 25.0], [1.0, 1.0]]]
    for count in (1, 2, 3, 4, 5, 8, 13):
        for reach in (1, 2, 3, 4, 9):
            x = sorted(generator.uniform(-100, 100) for _ in range(count))
            y = [generator.uniform(-1, 1) * 10 ** generator.randint(-3, 3) for _ in range(count)]
            places = [*x, *(generator.uniform(-110, 110) for _ in range(6))]
            groups.append([x, y, places, [generator.uniform(-1, 1) for _ in range(reach)]])
    given = "".join(struct.pack(f">{len(row)}d", *row).hex() + "\n" for group in groups for row in group)
    result = run_program(tmp_path, CALLS, capture_native_output=True, input_data=given)
    assert result.returncode == 0, result.stderr
    shown = iter(result.stdout.splitlines())
    for group in groups:
        x, y, places, kernel = ([Fraction(value) for value in row] for row in group)
        largest = max(abs(value) for value in y)
        # The most that one result adds up, so the most that its rounding can be off by
        for index, expected in enumerate(answers(x, y, places, kernel)):
            data = bytes.fromhex(next(shown))
            row = struct.unpack(f">{len(data) // 8}d", data)
            if index == 0 and places[: len(x)] == x:
                assert list(row[: len(x)]) == group[1]  # At a point, its value comes back without a rounding.
            assert len(row) == len(expected)
            limit = 1e-14 * float(largest) * (x[-1] - x[0] + len(y))
            assert all(abs(Fraction(value) - exact) <= limit for value, exact in zip(row, expected, strict=True)), group
    assert next(shown, None) is None
    checked = run_asan_binary(asan_binary(tmp_path, tmp_path / "build/program.ll"), input_data=given)
    assert (checked.returncode, checked.stdout) == (0, result.stdout), checked.stderr


def test_lists_matrices_and_a_type_that_only_the_program_knows(tmp_path: Path) -> None:
    source = """import std.numbers.series as series
from std.numbers.series import Outside, Overlap

fn chosen(as_list: bool) -> Union[list[float64], Matrix[float64]]:
    if as_list:
        return [1.0, 2.0, 4.0]
    return m![1, 2, 5]

fn main() -> None:
    let whole: Matrix[int32] = m![1, 2, 4]
    let small: Matrix[int8] = m![1, 2, 4]
    let narrow: Matrix[float32] = m![0.5, 1.5, 2.5]
    print(series.differences(whole))
    print(series.convolve(small, [1, 1], Overlap.Same))
    print(series.interpolate(small, whole, narrow, Outside.Nearest))
    print(series.interpolate(small, whole, whole))
    print(series.interpolate(small, whole, small).shape())
    print(series.interpolate(small, narrow, 3))
    print(series.integrate(narrow, whole))
    print(series.differences(chosen(true)))
    print(series.differences(chosen(false)))
    let empty: list[float64] = []
    print(`{series.differences(empty)} {series.differences([1])} {series.differences(m![1]).size()}`)
    print(`{series.integrate(empty)} {series.integrate(empty, empty)} {series.integrate([5], [1])}`)
    print(`{series.interpolate([1], [7], 1)} {series.interpolate([1], [7], empty)}`)
    print(whole)
"""
    expected = """[1, 2]
[1, 3, 6]
[1, 1.5, 2.5]
[1, 2, 4]
[3]
2
5
[1, 2]
[1, 3]
[] [] 0
0 0 0
7 []
[1, 2, 4]
"""
    run_with_asan(tmp_path, source, expected)


def test_a_nan_stays_in_the_results_that_use_it(tmp_path: Path) -> None:
    source = """import std.numbers.series as series
from std.numbers.series import Outside

fn main() -> None:
    let zero = 0.0
    let nan: float64 = zero / zero
    let infinity: float64 = 1.0 / zero
    let row = [1.0, 2.0, nan, 4.0, 5.0, 6.0]
    print(series.differences(row))
    print(series.moving_average(row, 2))
    print(series.moving_average([infinity, 1.0, 2.0], 2))
    print(series.convolve(row, [1.0, 1.0]))
    print(series.integrate(row))
    print(series.interpolate([0, 1, 2, 3, 4, 5], row, [0.5, 1.0, 1.5, 3.0, 3.5]))
    print(series.interpolate([0, 1], [5, 6], [nan, 1.0]))
    print(series.interpolate([0, 1], [5, 6], [nan, -infinity, infinity], Outside.Nearest))
"""
    expected = """[1, nan, nan, 1, 1]
[1.5, nan, nan, 4.5, 5.5]
[inf, 1.5]
[1, 3, nan, nan, 9, 11, 6]
nan
[1.5, 2, nan, 4, 4.5]
[nan, 6]
[nan, 5, 6]
"""
    run_with_asan(tmp_path, source, expected)


SHAPE = "in_a_row(x) and in_a_row(y)"


@pytest.mark.parametrize(
    ("line", "contract"),
    [
        ("series.interpolate(m![[1]], one, 1)", SHAPE),
        ("series.interpolate([1, 2], one, 1)", "size(x) == size(y)"),
        ("series.interpolate(empty, empty, 1)", "size(x) > 0"),
        ("series.interpolate([1, 1], [2, 3], 1)", "grows(numbers(x))"),
        ("series.interpolate([1, nan], [2, 3], 1)", "grows(numbers(x))"),
        ("series.interpolate([1, 2], [2, 3], [1, 2.5])", "outside == Outside.Nearest or inside(numbers(x), at)"),
        ("series.integrate(m![[1]])", "in_a_row(y)"),
        ("series.integrate(one, step=zero)", "step > 0.0"),
        ("series.integrate(one, one, 2)", "x is None or step == 1.0"),
        ("series.integrate(one, [1, 2])", "x is None or in_a_row(places_of(x)) and size(places_of(x)) == size(y)"),
        ("series.integrate(one, m![[1]])", "x is None or in_a_row(places_of(x)) and size(places_of(x)) == size(y)"),
        ("series.integrate([1, 2], [2, 1])", "grows(numbers(places_of(x)))"),
        ("series.differences(m![[1, 2]])", "in_a_row(values)"),
        ("series.moving_average(one, 2)", "1 <= window <= size(values)"),
        ("series.moving_average(one, empty.len())", "1 <= window <= size(values)"),
        ("series.convolve(empty, one)", "size(values) > 0 and size(kernel) > 0"),
        ("series.convolve(one, [1, 2], Overlap.Valid)", "overlap != Overlap.Valid or size(kernel) <= size(values)"),
        ("series.correlate(one, empty)", "size(values) > 0 and size(pattern) > 0"),
        ("series.correlate(one, [1, 2], Overlap.Valid)", "overlap != Overlap.Valid or size(pattern) <= size(values)"),
    ],
)
def test_a_mistake_in_the_call_ends_the_program(tmp_path: Path, line: str, contract: str) -> None:
    source = (
        "import std.numbers.series as series\nfrom std.numbers.series import Overlap\n\nfn main() -> None:\n"
        "    let empty: list[float64] = []\n    let one = [1.0]\n    let zero = 0.0\n    let nan: float64 = zero / zero\n"
        f"    print({line})\n    print(nan + float64(empty.len() + one.len()))\n"
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert f"contract violated: requires {contract}\n" in result.stderr
    assert "caller: program.sl:9" in result.stderr


def test_in_classes_generics_tasks_and_constants(tmp_path: Path) -> None:
    source = """import std.numbers.series as series
from std.numbers.series import Outside, differences

record Line:
    values: list[float64]

class Sensor:
    pub times: list[float64] = [0.0, 1.0, 2.0]
    pub values: list[float64] = [1.0, 2.0, 4.0]

    pub fn at(self, time: float64, outside: Outside = Outside.Nearest) -> float64:
        return series.interpolate(self.times, self.values, time, outside) * 2.0

class Named(Sensor):
    pub fn smooth(self) -> list[float64]:
        return [...series.moving_average(self.values, 2), 9.0]

fn last[T](note: T, values: Matrix[float64]) -> Matrix[float64]:
    let twice = lambda m: Matrix[float64] => series.differences(series.differences(m))
    print(note)
    return twice(values)

fn steps(values: list[float64] = series.differences([1.0, 3.0])) -> list[float64]:
    return values

const STEPS: list[float64] = comptime(series.differences([1.0, 5.0]))

async fn later(values: list[float64]) -> list[float64]:
    return series.moving_average(values, 2)

async fn main() -> None:
    let sensor = Named()
    print(`{sensor.at(0.5)} {sensor.at(7)} {sensor.smooth()}`)
    print(last('last', m![1, 2, 4, 8]).sum())
    print(differences(await later([1, 3, 7])))
    let line = Line { values: differences([1, 2]) }
    print(`{steps()} {STEPS} {line.values}`)
    let chosen = series.differences
    print(chosen([1.0, 4.0]))
    print([1.0, 3.0] |> series.moving_average(2))
    let found = true ? differences([1, 2, 4]) : [3.0]
    found.append(7.0)
    for value in differences(found):
        print(value)
"""
    expected = "3 8 [1.5, 3, 9]\nlast\n3\n[3]\n[2] [4] [1]\n[3]\n[2]\n1\n5\n"
    run_with_asan(tmp_path, source, expected)
