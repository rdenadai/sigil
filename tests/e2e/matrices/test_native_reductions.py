"""Products, transpositions and reductions of matrices in running programs.

Coverage program: docs/examples/02-intermediate/24c-matrix-products.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.matrices.test_native_matrices import check
from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = E2E_SKIP


def test_the_first_nan_decides(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let q = m![2.0, 0.0, 1.0, 0.0] / m![1.0, 0.0, 1.0, 0.0]
print(q)
print(q.sum())
print(q.prod())
print(q.mean())
print(q.min())
print(q.max())
print(q.argmin())
print(q.argmax())
print(m![3, 1, 1, 3].argmin())
print(m![3, 1, 1, 3].argmax())
let x = m![[1.0, 5.0], [2.0, 0.0]]
x.set([0, 1], q.get([1]))
print(x.min(0))
print(x.max(axis=1))
print(x.argmax(0))
print(x.argmin(1))
""",
        "[2, nan, 1, nan]\nnan\nnan\nnan\nnan\nnan\n1\n1\n1\n0\n[[1, nan]]\n[[nan],\n [2]]\n[[1, 0]]\n[[1],\n [1]]\n",
    )


def test_empty_matrices(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let empty = matrix.zeros([0, 3])
print(empty.sum())
print(empty.prod())
print(empty.sum(0))
print(empty.prod(0))
print(empty.max(1).shape())
let mask: Matrix[bool] = matrix.full([0], true)
print(mask.all())
print(mask.any())
print(empty.transpose().shape())
print(empty.transpose().matmul(empty))
print(empty.matmul(matrix.ones([3, 2])).shape())
print(matrix.zeros([0, 2, 3]).matmul(matrix.ones([1, 3, 4])).shape())
print(matrix.scalar(2.0).transpose())
print(matrix.scalar(2.0).mean())
""",
        "0\n1\n[[0, 0, 0]]\n[[1, 1, 1]]\n[0, 1]\ntrue\nfalse\n[3, 0]\n[[0, 0, 0],\n [0, 0, 0],\n [0, 0, 0]]\n"
        "[0, 2]\n[0, 2, 4]\n2\n2\n",
    )


def test_operands_and_results_have_one_owner(tmp_path: Path) -> None:
    source = """
let shared = m![[1, 2], [3, 4]]

effect Ask:
    fn next() -> Matrix:
        ...

fn replace() -> Matrix:
    shared := m![[9, 9], [9, 9]]
    return m![[1, 0], [0, 1]]

fn axis() -> int64:
    shared := m![[7, 7], [7, 7]]
    return 0

fn pick(first: bool, a: Matrix, b: Matrix) -> Matrix:
    return a.matmul(first ? a : b)

fn work(m: Matrix) -> float64 & {Ask}:
    let product = m.matmul(perform Ask.next())
    let next = perform Ask.next()
    return next.matmul(product).sum() + m.sum()

fn main() -> None:
    # An argument replaces the variable while the old matrix is still needed.
    print(shared.matmul(replace()))
    print(shared.sum(axis()))
    let a = m![[1, 2], [3, 4]]
    let both = [a, a + 1]
    print(pick(true, a, a + 1) == pick(false, a, a.copy()))
    print(a.matmul(a + 1).matmul(both.get(1)))
    let maybe: Option[Matrix] = a
    print(a.matmul(maybe ?? a + 1))
    print(maybe?.transpose())
    print((a + 1).transpose().sum(1).max())
    print(a)
    let total = handle work(a):
        effect Ask.next():
            let first = resume m![[1, 0], [0, 1]]
            return first
    print(total)
"""
    run_with_asan(
        tmp_path,
        source,
        "[[1, 2],\n [3, 4]]\n[[18, 18]]\ntrue\n[[72, 95],\n [160, 211]]\n[[7, 10],\n [15, 22]]\n[[1, 3],\n [2, 4]]\n8\n"
        "[[1, 2],\n [3, 4]]\n20\n",
    )


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("empty.min()", "matrix.min: no elements to reduce in the shape [0, 3]"),
        ("empty.mean(0)", "matrix.mean: no elements to reduce in the shape [0, 3]"),
        ("empty.argmax(0)", "matrix.argmax: no elements to reduce in the shape [0, 3]"),
        ("small.sum(2)", "matrix.sum: axis 2 out of range for the shape [2, 2]"),
        ("small.max(-1)", "matrix.max: axis -1 out of range for the shape [2, 2]"),
        ("small.sum()", "matrix.sum: integer overflow at [1, 0]: the sum does not fit in int8"),
        ("small.prod(axis=0)", "matrix.prod: integer overflow at [1, 0]: the product does not fit in int8"),
        ("wide.mean()", "matrix.mean: the value 9007199254740993 at [1] has no exact float64"),
        ("small.matmul(small)", "matrix.matmul: integer overflow at [0, 0]: the sum of products does not fit in int8"),
        (
            "empty.matmul(empty)",
            "matrix.matmul: the shapes [0, 3] and [0, 3] do not fit together: a row of the first has length 3 and a "
            "column of the second 0",
        ),
        (
            "matrix.zeros([2, 1, 1]).matmul(matrix.zeros([3, 1, 1]))",
            "matrix.matmul: the shapes [2, 1, 1] and [3, 1, 1] do not fit together: axis 0 of the result",
        ),
        ("empty.matmul(matrix.scalar(1.0))", "matrix.matmul: a matrix with the shape [] has no axis to multiply over"),
        (
            "matrix.zeros([4294967296, 0]).matmul(matrix.zeros([0, 4294967296]))",
            "matrix.matmul: too many elements for the shape [4294967296, 4294967296]",
        ),
    ],
)
def test_an_operation_without_a_result_stops_the_program(tmp_path: Path, line: str, message: str) -> None:
    source = f"""
import std.numbers.matrix as matrix

fn main() -> None:
    let empty = matrix.zeros([0, 3])
    let small: Matrix[int8] = m![[100, 1], [100, 2]]
    let wide: Matrix[int64] = m![1, 9007199254740993]
    print('start')
    print({line})
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stdout) == (1, "start\n"), result.stderr
    assert result.stderr.startswith(f"Runtime error: {message}")


def test_the_checked_product_returns_the_problem(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let a: Matrix[int8] = m![[100, 1], [1, 2]]
print(matrix.matmul(a, m![1, 2]))
print(matrix.matmul(a, a))
""",
        "Ok([102, 5])\nErr(MatrixError { reason: Overflow, message: matrix.matmul: integer overflow at [0, 0]: "
        "the sum of products does not fit in int8 })\n",
    )


def test_optimized_products(tmp_path: Path) -> None:
    source = """
import std.numbers.matrix as matrix

fn main() -> None:
    let a = matrix.full([30, 40], 1.5)
    let b = matrix.full([40, 20], 2)
    print(a.matmul(b).max(0).mean())
    print(a.matmul(b).transpose().sum(1).min())
"""
    run_with_asan(tmp_path, source, "120\n3600\n", optimize=True)
