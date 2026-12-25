"""Native behaviour of `std.numbers.linalg`, compared with exact fractions in Python, in a plain build and under
AddressSanitizer.

Coverage program: docs/examples/02-intermediate/38-linear-algebra.sl.
"""

from __future__ import annotations

import math
import random
import struct
from collections.abc import Sequence
from fractions import Fraction
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, asan_binary, run_asan_binary, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

Rows = list[list[Fraction]]
# Two equations in units so far apart that the second one is noise for least squares, and not for the others.
FAR_ROWS = [[3e200, 1e200], [1e-200, 2e-200]]

# Each line of the input is the number of columns and the bytes of a matrix. Two lines belong together: `a` and `b`.
CALLS = """import std.formats.binary as binary
import std.formats.encoding as encoding
import std.files.io as io
import std.numbers.linalg as linalg
import std.numbers.matrix as matrix
from std.numbers.linalg import LinalgError

fn matrix_of(line: string) -> Result[Matrix[float64], Error]:
    let parts = line.split(' ')
    let width: int64 = match int64.parse(parts.get(0)):
        Ok(count) => count
        Err(_) => 0
    let data = binary.Reader(try encoding.from_hex(parts.get(1)))
    let values: list[float64] = []
    loop data.left() > 0:
        values.append(try data.float(8))
    return Ok(try matrix.from_flat(values, [values.len() // width, width]))

fn text_of(values: Matrix[float64]) -> string:
    let out = binary.Writer()
    for index in 0..values.size():
        out.float(values.reshape([values.size()]).get([index]), 8)
    return encoding.hex(out.to_bytes())

fn answer(found: Result[Matrix[float64], LinalgError]) -> string:
    return match found:
        Ok(x) => text_of(x)
        Err(_) => 'singular'

fn main() -> Result[None, Error]:
    let first = ''
    for line in io.stdin().lines():
        if first == '':
            first := line
            continue
        let a = try matrix_of(first)
        let b = try matrix_of(line)
        print(answer(linalg.least_squares(a, b)))
        print(linalg.rank(a))
        print(text_of(m![linalg.norm(a)]))
        if a.shape().get(0) == a.shape().get(1):
            print(answer(linalg.solve(a, b)))
            print(answer(linalg.inverse(a)))
            print(text_of(m![linalg.determinant(a)]))
        first := ''
    return Ok(None)
"""


def exact(a: Rows, b: Rows) -> tuple[Rows | None, Fraction]:
    """The solution of a square system, or None, and the determinant."""
    size = len(a)
    rows = [[*left, *right] for left, right in zip(a, b, strict=True)]
    determinant = Fraction(1)
    for column in range(size):
        pivot = next((row for row in range(column, size) if rows[row][column]), None)
        if pivot is None:
            return None, Fraction(0)
        if pivot != column:
            rows[column], rows[pivot], determinant = rows[pivot], rows[column], -determinant
        scale = rows[column][column]
        determinant *= scale
        rows[column] = [value / scale for value in rows[column]]
        for other in range(size):
            factor = rows[other][column]
            if other != column and factor:
                rows[other] = [value - factor * part for value, part in zip(rows[other], rows[column], strict=True)]
    return [row[size:] for row in rows], determinant


def product(a: Rows, b: Rows) -> Rows:
    return [[sum((x * y for x, y in zip(row, column, strict=True)), Fraction(0)) for column in zip(*b)] for row in a]


def closest(a: Rows, b: Rows) -> Rows | None:
    turned = [list(row) for row in zip(*a)]
    return exact(product(turned, a), product(turned, b))[0]


def is_near(shown: str, expected: Rows, limit: float, units: Sequence[Fraction] | None = None) -> bool:
    """Whether each column of the result is as near as `limit` parts of its largest value, with each row in its unit."""
    units = units or [Fraction(1)] * len(expected)
    data = bytes.fromhex(shown)
    values = [Fraction(value) for value in struct.unpack(f">{len(data) // 8}d", data)]
    columns = [values[index :: len(expected[0])] for index in range(len(expected[0]))]
    return all(
        abs(value - wanted) * unit <= Fraction(limit) * max(abs(part) * size for part, size in zip(column, units))
        for found, column in zip(columns, zip(*expected), strict=True)
        for value, wanted, unit in zip(found, column, units, strict=True)
    )


def table(generator: random.Random, height: int, width: int, scale: int = 0) -> list[list[float]]:
    return [
        [generator.uniform(-1, 1) * 2.0 ** generator.randint(-scale, scale) for _ in range(width)]
        for _ in range(height)
    ]


def test_every_result_against_exact_numbers(tmp_path: Path) -> None:
    generator = random.Random(89)
    # The part of the largest value that an answer can be off by. It grows as the matrix comes near a singular one.
    cases: list[tuple[list[list[float]], list[list[float]], float]] = [
        ([[2, 1], [1, 3]], [[3], [5]], 1e-15),
        ([[1, 0], [1, 1], [1, 2]], [[1], [3], [5]], 1e-14),
        ([[1, 2], [2, 4]], [[1], [2]], 0),
        ([[0, 1], [1, 0]], [[3], [4]], 0),
        # Rows and columns in units that are far apart are no reason to call a matrix singular.
        ([[1, 0], [0, 1e-200]], [[1], [2]], 1e-15),
        ([[1e-300, 0], [0, 1e300]], [[1e-5], [2]], 1e-15),
        (FAR_ROWS, [[1], [2]], 1e-14),
    ]
    for size in (1, 2, 3, 5, 8, 20):
        cases.append((table(generator, size, size), table(generator, size, 2), 1e-12))
        cases.append((table(generator, size, size, 20), table(generator, size, 1), 1e-10))
        cases.append((table(generator, size + 3, size), table(generator, size + 3, 2), 1e-12))
    for size in (3, 6, 9):
        hilbert = [[1 / (row + column + 1) for column in range(size)] for row in range(size)]
        cases.append((hilbert, table(generator, size, 1), 1e-15 * 34**size))
    lines = [
        f"{len(part[0])} {struct.pack(f'>{len(part) * len(part[0])}d', *(value for row in part for value in row)).hex()}\n"
        for a, b, _ in cases
        for part in (a, b)
    ]
    result = run_program(tmp_path, CALLS, capture_native_output=True, input_data="".join(lines))
    assert result.returncode == 0, result.stderr
    shown = iter(result.stdout.splitlines())
    for left, right, limit in cases:
        a, b = ([[Fraction(value) for value in row] for row in part] for part in (left, right))
        size = len(left[0])
        found = None if left == FAR_ROWS else closest(a, b)
        line = next(shown)
        # Reflections mix the rows, so what they round is measured in the unit of each column of `a`.
        units = [max(map(abs, column)) for column in zip(*a)]
        assert line == "singular" if found is None else is_near(line, found, max(limit, 1e-14), units), (left, line)
        rank = int(next(shown))
        spread = max(abs(value) for row in left for value in row) / min(abs(v) for row in left for v in row if v)
        assert rank == (1 if found is None or spread > 1e150 else size), left
        length = math.hypot(*(value for row in left for value in row))
        assert is_near(next(shown), [[Fraction(length)]], 1e-15), left
        if len(left) == size:
            solution, determinant = exact(a, b)
            line = next(shown)
            assert line == "singular" if solution is None else is_near(line, solution, limit), (left, line)
            identity = [[Fraction(row == column) for column in range(size)] for row in range(size)]
            inverse = exact(a, identity)[0]
            line = next(shown)
            assert line == "singular" if inverse is None else is_near(line, inverse, limit), (left, line)
            assert is_near(next(shown), [[determinant]], max(limit, 1e-14)), left
    assert next(shown, None) is None
    checked = run_asan_binary(asan_binary(tmp_path, tmp_path / "build/program.ll"), input_data="".join(lines))
    assert (checked.returncode, checked.stdout) == (0, result.stdout), checked.stderr


def test_large_matrices_and_matrices_without_an_answer(tmp_path: Path) -> None:
    source = """import std.numbers.linalg as linalg
import std.numbers.matrix as matrix
from std.numbers.linalg import LinalgError
from std.numbers.random import Rng, seeded

fn answered[T](found: Result[T, LinalgError]) -> bool:
    return match found:
        Ok(_) => true
        Err(_) => false

fn table(random: Rng, rows: int64, columns: int64) -> Matrix[float64]:
    let found: Matrix[float64] = matrix.zeros([rows, columns])
    for row in 0..rows:
        for column in 0..columns:
            found.set([row, column], random.float() * 2.0 - 1.0)
    return found

fn main() -> Result[None, Error]:
    let random = seeded(89)
    # More rows than one block of the elimination, and more questions than one block of columns
    for size in [47, 48, 49, 150]:
        let a = table(random, size, size)
        let b = table(random, size, 100)
        let x = try linalg.solve(a, b)
        print(linalg.norm(a.matmul(x) - b) < 1e-9)
        print(linalg.norm(a.matmul(try linalg.inverse(a)) - matrix.eye(size)) < 1e-9)
        # What least squares leaves is at a right angle to every column.
        let tall = table(random, size + 60, size)
        let y = table(random, size + 60, 3)
        let left = tall.matmul(try linalg.least_squares(tall, y)) - y
        print(linalg.norm(tall.transpose().matmul(left)) < 1e-9)
        # One rank less: rounding hides the zero, and the condition still shows it.
        let singular = table(random, size, size - 1).matmul(table(random, size - 1, size))
        print(`{linalg.rank(singular)} {answered(linalg.solve(singular, b))} {answered(linalg.inverse(singular))}`)
        print(answered(linalg.least_squares(singular, b)))
    return Ok(None)
"""
    expected = "".join(f"true\ntrue\ntrue\n{size - 1} false false\nfalse\n" for size in (47, 48, 49, 150))
    run_with_asan(tmp_path, source, expected)


def test_types_shapes_and_values_without_a_number(tmp_path: Path) -> None:
    source = """import std.numbers.linalg as linalg
import std.numbers.matrix as matrix
from std.numbers.linalg import LinalgError

fn answered[T](found: Result[T, LinalgError]) -> bool:
    return match found:
        Ok(_) => true
        Err(_) => false

fn main() -> Result[None, Error]:
    let whole: Matrix[int32] = m![[2, 1], [1, 3]]
    let small: Matrix[int8] = m![[2, 1], [1, 3]]
    let narrow: Matrix[float32] = m![[2, 1], [1, 3]]
    print(try linalg.solve(whole, small))
    print((try linalg.solve(narrow, m![3, 5])).get([0]))
    let single: Matrix[float32] = try linalg.inverse(narrow)
    print(single)
    # A tenth as a float32 is not a tenth, so these rows are the same as far as a float32 can tell.
    let near: Matrix[float32] = m![[0.1, 0.3], [0.3, 0.9]]
    let same = m![[0.1, 0.3], [0.3, 0.90000001]]
    print(`{answered(linalg.inverse(near))} {linalg.rank(near)} {answered(linalg.inverse(same))} {linalg.rank(same)}`)
    let either: Union[Matrix[float64], Matrix[float32]] = narrow
    print(linalg.inverse(either))

    let empty: Matrix[float64] = matrix.zeros([0, 0])
    let nothing: Matrix[float64] = matrix.zeros([3, 0])
    print((try linalg.inverse(empty)).shape())
    print(`{linalg.determinant(empty)} {linalg.rank(empty)} {linalg.norm(empty)}`)
    print((try linalg.least_squares(nothing, m![1, 2, 3])).shape())
    print((try linalg.solve(whole, matrix.zeros[float64]([2, 0]))).shape())
    print(`{linalg.rank(nothing)} {linalg.rank(m![[0, 0], [0, 0]])} {linalg.rank(m![[1, 2, 3], [2, 4, 6]])}`)

    let zero = 0.0
    let nan: float64 = zero / zero
    let infinity: float64 = 1.0 / zero
    print(try linalg.solve(m![[1, nan], [0, 1]], m![1, 2]))
    print(try linalg.solve(m![[1, 0], [0, 1]], m![[nan, 1], [1, 2]]))
    print(try linalg.least_squares(m![[1], [infinity]], m![1, 2]))
    print(`{linalg.determinant(m![[nan]])} {linalg.norm(m![1, nan])} {linalg.norm(m![1, -infinity])}`)
    print(`{abs(linalg.norm(m![3.0e200, 4.0e200]) / 5.0e200 - 1.0) < 1e-15} {linalg.norm(m![[0, 0]])}`)
    print(abs(linalg.norm(m![[3.0e-200], [4.0e-200]]) / 5.0e-200 - 1.0) < 1e-15)
    print(linalg.determinant(m![[1.0e200, 0, 0], [0, 1.0e200, 0], [0, 0, 1.0e-300]]) / 1.0e100)
    print(whole)
    return Ok(None)
"""
    expected = """[[1, 0],
 [0, 1]]
0.8
[[0.6, -0.2],
 [-0.2, 0.4]]
false 1 true 2
Ok([[0.6, -0.2],
 [-0.2, 0.4]])
[0, 0]
1 0 0
[0]
[2, 0]
0 0 1
[nan, nan]
[[nan, 1],
 [nan, 2]]
[nan]
nan nan inf
true 0
true
1
[[2, 1],
 [1, 3]]
"""
    run_with_asan(tmp_path, source, expected)


@pytest.mark.parametrize(
    ("line", "contract"),
    [
        ("linalg.solve(wide, row)", "is_square(a)"),
        ("linalg.solve(row, row)", "is_square(a)"),
        ("linalg.solve(square, m![1, 2, 3])", "is_answer(b) and rows(a) == rows(b)"),
        ("linalg.solve(square, matrix.scalar(1.0))", "is_answer(b) and rows(a) == rows(b)"),
        ("linalg.least_squares(wide, row)", "is_table(a) and rows(a) >= columns(a)"),
        ("linalg.least_squares(square, m![1])", "is_answer(b) and rows(a) == rows(b)"),
        ("linalg.inverse(wide)", "is_square(a)"),
        ("linalg.determinant(wide)", "is_square(a)"),
        ("linalg.rank(row)", "is_table(a)"),
        ("linalg.rank(square * nan)", "is_finite(a)"),
    ],
)
def test_a_mistake_in_the_call_ends_the_program(tmp_path: Path, line: str, contract: str) -> None:
    source = (
        "import std.numbers.linalg as linalg\nimport std.numbers.matrix as matrix\n\nfn main() -> None:\n"
        "    let zero = 0.0\n    let nan: float64 = zero / zero\n    let row = m![1, 2]\n"
        "    let wide = m![[1, 2, 3], [4, 5, 6]]\n    let square = m![[1, 2], [3, 4]]\n"
        f"    print({line})\n    print(`{{row}} {{wide}} {{square}} {{nan}} {{matrix.eye[float64](1)}}`)\n"
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert f"contract violated: requires {contract}\n" in result.stderr
    assert "caller: program.sl:10" in result.stderr


def test_in_classes_generics_tasks_and_constants(tmp_path: Path) -> None:
    source = """import std.numbers.linalg as linalg
from std.numbers.linalg import LinalgError, inverse

class Model:
    pub weights: Matrix[float64] = m![0, 0]

    pub fn learn(self, inputs: Matrix[float64], targets: Matrix[float64]) -> Result[None, Error]:
        self.weights := try linalg.least_squares(inputs, targets)
        return Ok(None)

class Line(Model):
    pub fn at(self, x: float64) -> float64:
        return (m![1.0, x] * self.weights).sum()

fn undone[T](note: T, a: Matrix[float64]) -> Result[T, LinalgError]:
    let there = try inverse(a)
    let back = try inverse(there)
    return linalg.norm(back - a) < 1e-12 ? Ok(note) : Err(LinalgError { message: 'far' })

const SIZE: float64 = comptime(linalg.determinant(m![[2, 0], [0, 4]]))

async fn later(a: Matrix[float32]) -> Result[Matrix[float32], LinalgError]:
    return linalg.solve(a, a)

async fn main() -> Result[None, Error]:
    let line = Line()
    try line.learn(m![[1, 0], [1, 1], [1, 2]], m![1, 3, 5])
    print(abs(line.at(10.0) - 21.0) < 1e-12)
    print(undone('same', m![[2, 1], [1, 3]]))
    print(try await later(m![[2, 1], [1, 3]]))
    let chosen = linalg.inverse
    print(`{SIZE} {chosen(m![[2]])}`)
    let text = match linalg.solve(m![[1, 2], [2, 4]], m![1, 2]):
        Ok(x) => `{x}`
        Err(error) => error.message
    print(text)
    try line.learn(m![[1, 1], [2, 2]], m![1, 2])
    return Ok(None)
"""
    expected = (
        "true\nOk(same)\n[[1, 0],\n [0, 1]]\n8 Ok([[0.5]])\n"
        "linalg.solve: the matrix is singular, so there is no single answer\n"
    )
    run_with_asan(tmp_path, source, expected, exit_code=1)
