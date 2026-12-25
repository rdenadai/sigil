"""Arithmetic on matrices in running programs: broadcasting, errors, and who owns the results.

Coverage program: docs/examples/02-intermediate/24b-matrix-arithmetic.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.matrices.test_native_matrices import check
from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = E2E_SKIP


def test_shapes_broadcast_also_when_empty_or_without_axes(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let row = m![[1, 2, 3]]
let column = m![[10], [20]]
print(row + column)
print(m![[[1], [2]], [[3], [4]]] * m![10, 100])
print((matrix.zeros([0, 3]) + row).shape())
print((matrix.zeros([2, 1, 0]) * matrix.zeros([3, 1])).shape())
print((matrix.zeros([0]) + 1).shape())
let one = matrix.scalar(2.0)
print(one * one + 1)
print((one + 1).shape())
print(one + row)
print((matrix.zeros([1]) + matrix.zeros([0])).shape())
""",
        "[[11, 12, 13],\n [21, 22, 23]]\n[[[10, 100],\n  [20, 200]],\n [[30, 300],\n  [40, 400]]]\n"
        "[0, 3]\n[2, 3, 0]\n[0]\n5\n[]\n[[3, 4, 5]]\n[0]\n",
    )


def test_floats_follow_the_scalar_rules(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let zero = m![0.0, 0.0, 0.0]
print(m![1.0, -1.0, 0.0] / zero)
print(zero.negate())
print(zero.negate() + zero)
print(zero.negate() == zero)
let small: Matrix[float32] = m![0.1]
print(small + 0.2)
print(m![0.1] + 0.2)
let ids: Matrix[int64] = m![1, 9007199254740992]
print(ids / 3)
""",
        "[inf, -inf, nan]\n[-0, -0, -0]\n[0, 0, 0]\ntrue\n[0.3]\n[0.30000000000000004]\n"
        "[0.3333333333333333, 3002399751580330.5]\n",
    )


def test_a_compound_assignment_makes_a_new_matrix(tmp_path: Path) -> None:
    source = """
let shared: Matrix[int32] = m![1, 2]

class Box:
    pub m: Matrix[int32]
    fn new(m: Matrix[int32]):
        self.m = m

protocol HasMatrix:
    m: Matrix[int32]

fn grow(holder: HasMatrix) -> None:
    holder.m += 1

fn replace() -> Matrix[int32]:
    shared := m![100, 200]
    return m![1, 1]

fn bump(m: Matrix[int32]) -> Matrix[int32]:
    m += 5
    return m

fn main() -> None:
    let a: Matrix[int32] = m![[1, 2], [3, 4]]
    let same = a
    a += a
    a *= m![[1], [2]]
    a -= a + a
    print(a)
    print(same)
    print(bump(same) is same)
    print(same)
    let row: Matrix[int32] = m![1, 2]
    row += same
    print(row)
    # The value replaces the variable while the old matrix is still needed.
    shared += replace()
    print(shared)
    shared *= shared
    print(shared + replace())
    let box = Box(same)
    box.m += box.m
    grow(box)
    print(box.m)
    print(same)
    let maybe: Option[Matrix[int32]] = same
    maybe += same
    print(maybe)
    let last = (same += 1)
    last.set([0, 0], 50)
    print(same)
"""
    run_with_asan(
        tmp_path,
        source,
        "[[-2, -4],\n [-12, -16]]\n[[1, 2],\n [3, 4]]\nfalse\n[[1, 2],\n [3, 4]]\n[[2, 4],\n [4, 6]]\n"
        "[2, 3]\n[5, 10]\n[[3, 5],\n [7, 9]]\n[[1, 2],\n [3, 4]]\n[[2, 4],\n [6, 8]]\n[[50, 3],\n [4, 5]]\n",
    )


def test_an_operand_that_something_else_holds_never_changes(tmp_path: Path) -> None:
    source = """
let kept: list[Matrix[int32]] = []

record Pair:
    m: Matrix[int32]

fn keep(m: Matrix[int32]) -> Matrix[int32]:
    kept.append(m)
    return m

fn fresh() -> Matrix[int32]:
    return m![1, 2]

fn main() -> None:
    let sum = fresh() + 1 + keep(fresh()) + keep(fresh() * 2)
    print(sum)
    print(kept)
    let pair = Pair { m: fresh() }
    print(pair.m + 1)
    print(pair.m + pair.m)
    let copy = pair.m + 0
    copy.set([0], 9)
    print(pair)
    let (left, right) = (fresh(), 3)
    print(left * right - left)
    print(left)
    let add = lambda m: Matrix[int32] -> Matrix[int32] => m + left
    print(add(left) + add(left))
    print(match 1:
        1 => fresh() + fresh()
        _ => fresh())
    for m in kept:
        m += 100
    print(kept)
"""
    run_with_asan(
        tmp_path,
        source,
        "[5, 9]\n[[1, 2], [2, 4]]\n[2, 3]\n[2, 4]\nPair { m: [1, 2] }\n[2, 4]\n[1, 2]\n[4, 8]\n[2, 4]\n"
        "[[1, 2], [2, 4]]\n",
    )


def test_effects_suspend_inside_arithmetic(tmp_path: Path) -> None:
    source = """
effect Ask:
    fn next(n: int32) -> Matrix[int32]:
        ...

fn work() -> Matrix[int32] & {Ask}:
    let total: Matrix[int32] = m![0, 0]
    for i in [1, 2]:
        total += perform Ask.next(i)
    let x = total * 2 + perform Ask.next(5)
    return (perform Ask.next(1)) * (perform Ask.next(2)) + x - total

fn main() -> None:
    let twice = handle work():
        effect Ask.next(n):
            let first = resume m![n, n * 10]
            return first
    print(twice)
"""
    run_with_asan(tmp_path, source, "[10, 280]\n")


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("m + m![1, 2, 3]", "matrix +: the shapes [2, 2] and [3] do not fit together: axis 1 of the result would need"),
        ("m + 28", "matrix +: integer overflow at [0, 1]: 100 + 28 does not fit in int8"),
        ("copy() - m - 101", "matrix -: integer overflow at [1, 0]: -100 - 101 does not fit in int8"),
        ("copy() * m![[1], [2]]", "matrix *: integer overflow at [1, 0]: -100 * 2 does not fit in int8"),
        ("low.negate()", "matrix.negate: integer overflow at [1]: the opposite of -128 does not fit in int8"),
        ("low.abs()", "matrix.abs: integer overflow at [1]: the opposite of -128 does not fit in int8"),
        ("wide / 2", "matrix /: the value 9007199254740993 at [1] has no exact float64"),
        ("1 / wide", "matrix /: the value 9007199254740993 at [1] has no exact float64"),
        (
            "matrix.zeros([4294967296, 1, 0]) + matrix.zeros([1, 4294967296, 0])",
            "matrix +: too many elements for the shape [4294967296, 4294967296, 0]",
        ),
    ],
)
def test_an_operation_without_a_result_stops_the_program(tmp_path: Path, line: str, message: str) -> None:
    source = f"""
import std.numbers.matrix as matrix

fn copy() -> Matrix[int8]:
    return m![[0, 100], [-100, 100]]

fn main() -> None:
    let m: Matrix[int8] = {"m![[0, 0], [0, 1]]" if line.startswith("copy() - ") else "copy()"}
    let low: Matrix[int8] = m![0, -128]
    let wide: Matrix[int64] = m![1, 9007199254740993]
    print('start')
    print({line})
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stdout) == (1, "start\n"), result.stderr
    assert result.stderr.startswith(f"Runtime error: {message}")


def test_checked_functions_return_the_problem(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let a: Matrix[int8] = m![[1, 2], [100, 4]]
print(matrix.add(a, m![1, 2]))
print(matrix.subtract(a, a))
print(matrix.multiply(a, a))
print(matrix.divide(a, m![2, 4]))
print(matrix.add(a, m![1, 2, 3]))
let wide: Matrix[int64] = m![9007199254740993]
print(matrix.divide(wide, wide))
print(a)
""",
        "Ok([[2, 4],\n [101, 6]])\nOk([[0, 0],\n [0, 0]])\n"
        "Err(MatrixError { reason: Overflow, message: matrix.multiply: integer overflow at [1, 0]: "
        "100 * 100 does not fit in int8 })\n"
        "Ok([[0.5, 0.5],\n [50, 1]])\n"
        "Err(MatrixError { reason: Shape, message: matrix.add: the shapes [2, 2] and [3] do not fit together: "
        "axis 1 of the result would need length 2 and 3 })\n"
        "Err(MatrixError { reason: Conversion, message: matrix.divide: the value 9007199254740993 at [0] "
        "has no exact float64 })\n[[1, 2],\n [100, 4]]\n",
    )


def test_optimized_arithmetic(tmp_path: Path) -> None:
    source = """
fn main() -> None:
    let m: Matrix[int32] = m![[1, 2, 3, 4, 5, 6, 7, 8, 9], [9, 8, 7, 6, 5, 4, 3, 2, 1]]
    let f = m![1, 2, 3, 4, 5, 6, 7, 8, 9]
    print(m * 2 - m![[1], [2]])
    print((f + 1) * f / 2 - f)
"""
    run_with_asan(
        tmp_path,
        source,
        "[[1, 3, 5, 7, 9, 11, 13, 15, 17],\n [16, 14, 12, 10, 8, 6, 4, 2, 0]]\n[0, 1, 3, 6, 10, 15, 21, 28, 36]\n",
        optimize=True,
    )
