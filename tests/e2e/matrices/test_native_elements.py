"""Comparisons, masks, mathematics, and rearrangements of matrices in running programs.

Coverage program: docs/examples/02-intermediate/24d-matrix-masks.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.matrices.test_native_matrices import check
from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = E2E_SKIP


def test_nan_and_signed_zero(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let q = m![2.0, 0.0, 1.0, 0.0] / m![1.0, 0.0, 0.0, 1.0]
print(q)
print(matrix.is_nan(q))
print(matrix.is_finite(q))
print(matrix.equal(q, q))
print(matrix.not_equal(q, q))
print(matrix.less(q, q))
print(matrix.minimum(q, 1))
print(matrix.maximum(1, q))
print(q.clip(0, 1.5))
print(q.sort(0))
print(q.argsort(0))
print(q.cumsum(0))
print(m![-1.0, 0.0].sqrt())
print(m![0.0, -1.0].log())
print(m![0.5, 1.5, 2.5, -0.5].round())
print(m![3.0, 1.0, 3.0, 1.0].argsort(0))
""",
        "[2, nan, inf, 0]\n[false, true, false, false]\n[true, false, false, true]\n[true, false, true, true]\n"
        "[false, true, false, false]\n[false, false, false, false]\n[1, nan, 1, 0]\n[2, nan, inf, 1]\n"
        "[1.5, nan, 1.5, 0]\n[0, 2, inf, nan]\n[3, 0, 2, 1]\n[2, nan, nan, nan]\n[nan, 0]\n[-inf, nan]\n"
        "[0, 2, 2, -0]\n[1, 3, 0, 2]\n",
    )


def test_empty_matrices_and_matrices_without_axes(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let empty = matrix.zeros([0, 3])
let one = matrix.scalar(2.25)
print(matrix.less(empty, 1).shape())
print(matrix.where(matrix.less(empty, 1), empty, 0).shape())
print(empty.sort(0).shape())
print(empty.sort(1).shape())
print(empty.cumsum(0).shape())
print(empty.var(1).shape())
print(empty.sqrt().reshape([3, 0, 2]).permute_axes([2, 0, 1]).shape())
print(empty.convert[int8]())
print(matrix.greater(one, 2))
print(matrix.where(matrix.greater(one, 2), one, 0).sqrt())
print(one.permute_axes([]).reshape([1, 1]))
print(one.std())
""",
        "[0, 3]\n[0, 3]\n[0, 3]\n[0, 3]\n[0, 3]\n[0, 1]\n[2, 3, 0]\nOk([])\ntrue\n1.5\n[[2.25]]\n0\n",
    )


def test_conversions_keep_every_value_or_fail(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let wide: Matrix[int64] = m![9007199254740993, -128, 127, 2147483647]
print(wide.convert[float64]())
print(wide.convert[int64]())
print(m![-128, 127].convert[int8]())
print(m![[1, 128]].convert[int8]())
print(m![0.5].convert[int32]())
print(m![9223372036854775808.0].convert[int64]())
print(m![-9223372036854775808.0].convert[int64]())
print(m![1e40].convert[float32]())
print((m![1.0] / m![0.0]).convert[float32]())
print((m![0.0] / m![0.0]).convert[int32]())
print(m![0.1].convert[float32]())
print(matrix.less(m![1, 5], 3).convert[int8]())
""",
        "".join(
            f"{line}\n"
            for line in (
                "Err(MatrixError { reason: Conversion, message: matrix.convert: the value 9007199254740993 at [0] has no "
                "exact float64 })",
                "Ok([9007199254740993, -128, 127, 2147483647])",
                "Ok([-128, 127])",
                "Err(MatrixError { reason: Conversion, message: matrix.convert: the value 128 at [0, 1] has no exact int8 "
                "})",
                "Err(MatrixError { reason: Conversion, message: matrix.convert: the value 0.5 at [0] has no exact int32 })",
                "Err(MatrixError { reason: Conversion, message: matrix.convert: the value 9.223372036854776e+18 at [0] "
                "has no exact int64 })",
                "Ok([-9223372036854775808])",
                "Err(MatrixError { reason: Conversion, message: matrix.convert: the value 1e+40 at [0] is out of range "
                "for float32 })",
                "Ok([inf])",
                "Err(MatrixError { reason: Conversion, message: matrix.convert: the value nan at [0] has no exact int32 "
                "})",
                "Ok([0.1])",
                "Ok([1, 0])",
            )
        ),
    )


def test_operands_and_results_have_one_owner(tmp_path: Path) -> None:
    source = """
import std.numbers.matrix as matrix

let shared: Matrix[int32] = m![1, 2]

effect Ask:
    fn next() -> Matrix[int32]:
        ...

fn replace() -> Matrix[int32]:
    shared := m![5, 5]
    return m![1, 9]

fn shape() -> list[int64]:
    shared := m![7, 7]
    return [2, 1]

fn same[T](a: Matrix[T], b: Matrix[T]) -> bool:
    return matrix.equal(a, b).all()

fn work(m: Matrix[int32]) -> Matrix[int32] & {Ask}:
    return matrix.where(matrix.less(m, perform Ask.next()), m, perform Ask.next())

fn main() -> None:
    # An argument replaces the variable while the old matrix is still needed.
    print(matrix.minimum(shared, replace()))
    print(shared.reshape(shape()))
    print(matrix.where(m![[true], [false]], shared, shared + 1))
    print(same(shared, shared.copy()))
    let maybe: Option[Matrix[int32]] = shared
    print(maybe?.clip(0, 6))
    print(shared |> matrix.less(3))
    let less = matrix.less[int32]
    print(less(shared, shared + 1).both(matrix.greater(shared, 0)).negated())
    let lists = [m![3, 1, 2].sort(0), m![0]]
    print(lists)
    let kept = handle work(m![1, 8]):
        effect Ask.next():
            let first = resume m![4, 4]
            return first
    print(kept)
"""
    run_with_asan(
        tmp_path,
        source,
        "[1, 2]\n[[5],\n [5]]\n[[7, 7],\n [8, 8]]\ntrue\n[6, 6]\n[false, false]\n[false, false]\n"
        "[[1, 2, 3], [0]]\n[1, 4]\n",
    )


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("matrix.less(m, m![1, 2, 3])", "matrix.less: the shapes [2, 2] and [3] do not fit together"),
        ("matrix.greater_equal(m![1, 2, 3], m)", "matrix.greater_equal: the shapes [3] and [2, 2] do not fit together"),
        ("mask.both(m![true, false, true])", "matrix.both: the shapes [2, 2] and [3] do not fit together"),
        ("matrix.where(mask, m, m![1, 2, 3])", "matrix.where: the shapes [2, 2] and [3] do not fit together"),
        ("matrix.where(mask, m![1, 2, 3], m)", "matrix.where: the shapes [2, 2] and [3] do not fit together"),
        ("m.clip(3, 2)", "matrix.clip: the lower bound must not be above the upper one"),
        ("m.clip(nan, 2)", "matrix.clip: the lower bound must not be above the upper one"),
        ("m.reshape([3])", "matrix.reshape: the shape [2, 2] has 4 elements, and [3] needs 3"),
        ("m.reshape([-1, 4])", "matrix.reshape: dimension 0 is negative in the shape [-1, 4]"),
        ("m.permute_axes([0])", "matrix.permute_axes: the axes [0] do not name each axis of the shape [2, 2] once"),
        ("m.permute_axes([0, 0])", "matrix.permute_axes: the axes [0, 0] do not name each axis"),
        ("m.permute_axes([0, 2])", "matrix.permute_axes: the axes [0, 2] do not name each axis"),
        ("m.sort(2)", "matrix.sort: axis 2 out of range for the shape [2, 2]"),
        ("m.argsort(-1)", "matrix.argsort: axis -1 out of range for the shape [2, 2]"),
        ("m.cumsum(2)", "matrix.cumsum: axis 2 out of range for the shape [2, 2]"),
        ("small.cumsum(0)", "matrix.cumsum: integer overflow at [1, 0]: the sum does not fit in int8"),
        ("small.cumprod(1)", "matrix.cumprod: integer overflow at [1, 1]: the product does not fit in int8"),
        ("m.std(ddof=4)", "matrix.std: ddof 4 needs more than 4 elements, not 4"),
        ("m.var(0, -1)", "matrix.var: ddof is -1, and it must be 0 or more"),
        ("matrix.zeros([0]).var()", "matrix.var: ddof 0 needs more than 0 elements, not 0"),
        ("wide.var()", "matrix.var: the value 9007199254740993 at [1] has no exact float64"),
        ("wide.quantile(1)", "matrix.quantile: the value 9007199254740993 has no exact float64"),
        ("m.quantile(1.5)", "matrix.quantile: the part is 1.5, and it must be from 0 to 1"),
        ("m.quantile(nan, 0)", "matrix.quantile: the part is nan, and it must be from 0 to 1"),
        ("m.median(2)", "matrix.median: axis 2 out of range for the shape [2, 2]"),
        ("matrix.zeros([0]).median()", "matrix.median: no elements to reduce in the shape [0]"),
        ("matrix.zeros([0, 2]).median(0)", "matrix.median: no elements to reduce in the shape [0, 2]"),
    ],
)
def test_an_operation_without_a_result_stops_the_program(tmp_path: Path, line: str, message: str) -> None:
    source = f"""
import std.numbers.matrix as matrix

fn main() -> None:
    let zero = 0.0
    let nan = float64(zero / zero)
    let m = m![[1, 2], [3, 4]]
    let mask = matrix.less(m, 3)
    let small: Matrix[int8] = m![[100, 1], [100, 2]]
    let wide: Matrix[int64] = m![1, 9007199254740993]
    print('start')
    print({line})
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stdout) == (1, "start\n"), result.stderr
    assert result.stderr.startswith(f"Runtime error: {message}")


def test_medians_and_quantiles(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let m = m![[3, 1, 2], [9, 7, 8]]
print(`{m.median()} {m.quantile(0.25)} {m.quantile(1)}`)
print(m.median(0))
print(m.quantile(axis=1, part=0.25))
print(m.transpose().reshape([3, 1, 2]).median(0))
let whole: Matrix[int32] = m![1, 2]
let narrow: Matrix[float32] = m![0.1, 0.2, 0.3]
print(`{whole.median()} {narrow.quantile(1)}`)
print(narrow.median(0))
print(matrix.zeros([0, 3]).median(1).shape())
print(matrix.zeros([2, 0]).median(0).shape())
print(matrix.scalar(4.0).median())
print(m![1.7e308, -1.7e308].median())
let zero = 0.0
print(m![1.0 / zero, 1.0 / zero].median())
print(m![[1.0, zero / zero], [3.0, 4.0]].median(1))
print(m)
""",
        "5 2.25 9\n[[6, 4, 5]]\n[[1.5],\n [7.5]]\n[[[2, 8]]]\n1.5 0.3\n[0.2]\n[0, 1]\n[1, 0]\n4\n0\ninf\n"
        "[[nan],\n [3.5]]\n[[3, 1, 2],\n [9, 7, 8]]\n",
    )


def test_optimized_elements(tmp_path: Path) -> None:
    source = """
import std.numbers.matrix as matrix

fn main() -> None:
    let m = matrix.full([40, 50], 2.0).cumsum(1)
    print(matrix.where(matrix.greater(m, 50), m, 0).sum())
    print(m.permute_axes([1, 0]).sort(0).sqrt().max())
    print(m.std(1).mean())
"""
    run_with_asan(tmp_path, source, "76000\n10\n28.861739379323602\n", optimize=True)
