"""Sequences, joins, new shapes, and searches of matrices in running programs.

Coverage program: docs/examples/02-intermediate/24e-matrix-shapes.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.matrices.test_native_matrices import check
from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = E2E_SKIP


def test_sequences(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
print(matrix.arange(1, 1.3, 0.1))
print(matrix.arange(0, 1, 0.1).size())
print(matrix.arange(1, 0, -0.25))
print(matrix.arange(1, 0, 0.25).size())
print(matrix.arange[float32](0, 0.3, 0.1))
print(matrix.arange[int8](-128, 127, 100))
print(matrix.arange[int8](127, -128, -128))
print(matrix.arange[int64](-9223372036854775807, 9223372036854775807, 9223372036854775807))
print(matrix.arange[int64](3, 3, 1))
print(matrix.linspace(0, 1, 5))
print(matrix.linspace(3, 9, 1))
print(matrix.linspace(3, 9, 0))
print(matrix.linspace[float32](1, 0.1, 2))
print(matrix.linspace(-1e308, 1e308, 3))
print(matrix.linspace(0, 0.3, 4).get([3]) == 0.3)
print(matrix.eye[int8](2))
print(matrix.eye[bool](1))
print(matrix.eye(0).shape())
""",
        "[1, 1.1, 1.2]\n10\n[1, 0.75, 0.5, 0.25]\n0\n[0, 0.1, 0.2]\n[-128, -28, 72]\n[127, -1]\n"
        "[-9223372036854775807, 0]\n[]\n[0, 0.25, 0.5, 0.75, 1]\n[3]\n[]\n[1, 0.1]\n[-1e+308, 0, 1e+308]\ntrue\n"
        "[[1, 0],\n [0, 1]]\n[[true]]\n[0, 0]\n",
    )


def test_nan_infinity_and_signed_zero(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let q = m![2.0, 0.0, -0.0, 1.0, 0.0, 1.0] / m![1.0, 0.0, 1.0, 0.0, 0.0, 0.0]
print(q)
print(q.unique())
print(q.unique().searchsorted(q))
print(q.nonzero().reshape([5]))
print(matrix.isclose(q, q))
print(matrix.isclose(m![1.0, 1.0, 0.0], m![1.00001, 1.001, 0.00000001]))
print(matrix.isclose(m![1.0, 100.0], m![2, 102], rtol=0, atol=1))
print(matrix.isclose(q, 1e308, rtol=1))
""",
        "[2, nan, -0, inf, nan, inf]\n[-0, 2, inf, nan]\n[1, 3, 0, 2, 3, 2]\n[0, 1, 3, 4, 5]\n"
        "[true, false, true, true, false, true]\n[true, false, true]\n[true, false]\n"
        "[true, false, true, false, false, false]\n",
    )


def test_empty_matrices_and_matrices_without_axes(tmp_path: Path) -> None:
    check(
        tmp_path,
        """
let empty = matrix.zeros([0, 3])
let one = matrix.scalar(2.5)
print(matrix.concatenate([empty, matrix.ones([1, 3]), empty], 0))
print(matrix.concatenate([empty, empty], 1).shape())
print(matrix.stack([empty, empty], 2).shape())
print(matrix.stack([one, one], 0))
print(one.expand_dims(0))
print(one.unique())
print(one.nonzero().shape())
print(matrix.scalar(0).nonzero().shape())
print(empty.unique())
print(empty.nonzero().shape())
print(empty.flip(0).repeat(2, 1).shape())
print(empty.diagonal())
print(m![[1], [2]].repeat(0, 1).shape())
print(empty.expand_dims(2).squeeze(2).shape())
print(matrix.zeros([0]).searchsorted(one))
""",
        "[[1, 1, 1]]\n[0, 6]\n[0, 3, 2]\n[2.5, 2.5]\n[2.5]\n[2.5]\n[1, 0]\n[0, 0]\n[]\n[0, 2]\n[0, 6]\n[]\n[2, 0]\n[0, 3]\n0\n",
    )


def test_operands_and_results_have_one_owner(tmp_path: Path) -> None:
    source = """
import std.numbers.matrix as matrix

let shared: Matrix[int32] = m![1, 2]

effect Ask:
    fn next() -> Matrix[int32]:
        ...

fn axis() -> int64:
    shared := m![5, 5]
    return 0

fn join[T](parts: list[Matrix[T]]) -> Matrix[T]:
    return matrix.stack(parts, 0)

fn work(m: Matrix[int32]) -> Matrix[int32] & {Ask}:
    return matrix.concatenate([m, perform Ask.next(), m.flip(0)], 0)

fn main() -> None:
    # An argument replaces the variable while the old matrix is still needed.
    print(matrix.concatenate([shared, m![9]], axis()))
    print(shared.repeat(2, axis()))
    let parts = [shared, shared]
    print(join(parts))
    let joined = matrix.stack(parts, 1)
    joined.set([0, 0], 1)
    print(shared)
    print(matrix.stack([m![1, 2], m![3, 4]], 0).diagonal().searchsorted(m![2, 5]))
    print([shared, m![0]] |> matrix.concatenate(0))
    let kept = handle work(m![1, 8]):
        effect Ask.next():
            let first = resume m![4, 4]
            return first
    print(kept)
"""
    run_with_asan(
        tmp_path,
        source,
        "[1, 2, 9]\n[5, 5, 5, 5]\n[[5, 5],\n [5, 5]]\n[5, 5]\n[1, 2]\n[5, 5, 0]\n[1, 8, 4, 4, 8, 1]\n",
    )


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("matrix.arange(0, 1, 0)", "matrix.arange: the step is 0"),
        ("matrix.arange[int32](0, 1, 0)", "matrix.arange: the step is 0"),
        ("matrix.arange(0, nan, 1)", "matrix.arange: start, stop, and step must be finite"),
        ("matrix.arange(0, 1e300, 1)", "matrix.arange: too many elements for the shape"),
        ("matrix.arange[int64](-9223372036854775807, 9223372036854775807, 1)", "matrix.arange: too many elements"),
        ("matrix.linspace(0, 1, -1)", "matrix.linspace: dimension 0 is negative in the shape [-1]"),
        ("matrix.eye(-1)", "matrix.eye: dimension 0 is negative in the shape [-1, -1]"),
        ("matrix.concatenate(parts, 0)", "matrix.concatenate: the list has no matrix"),
        ("matrix.concatenate([m], 2)", "matrix.concatenate: axis 2 out of range for the shape [2, 3]"),
        (
            "matrix.concatenate([m, m![[1, 2]]], 0)",
            "matrix.concatenate: the shapes [2, 3] and [1, 2] differ at another axis than 0",
        ),
        ("matrix.concatenate([m, m![1]], 0)", "matrix.concatenate: the shapes [2, 3] and [1] differ at another axis"),
        ("matrix.stack([m, m.transpose()], 0)", "matrix.stack: the shapes [2, 3] and [3, 2] are not equal"),
        ("matrix.stack([m], 3)", "matrix.stack: axis 3 out of range for a new axis of the shape [2, 3]"),
        ("matrix.stack([deep], 0)", "matrix.stack: a matrix has at most 32 dimensions, not 33"),
        ("deep.expand_dims(0)", "matrix.expand_dims: a matrix has at most 32 dimensions, not 33"),
        ("m.expand_dims(-1)", "matrix.expand_dims: axis -1 out of range for a new axis of the shape [2, 3]"),
        ("m.squeeze(1)", "matrix.squeeze: axis 1 has length 3 and not 1 in the shape [2, 3]"),
        ("m.squeeze(2)", "matrix.squeeze: axis 2 out of range for the shape [2, 3]"),
        ("m.flip(2)", "matrix.flip: axis 2 out of range for the shape [2, 3]"),
        ("m.repeat(2, 5)", "matrix.repeat: axis 5 out of range for the shape [2, 3]"),
        ("m.repeat(-1, 0)", "matrix.repeat: the count is -1, and it must be 0 or more"),
        ("m.repeat(9223372036854775807, 0)", "matrix.repeat: too many elements for the shape"),
        ("m![1].diagonal()", "matrix.diagonal: needs two dimensions, not the shape [1]"),
        ("m.searchsorted(m)", "matrix.searchsorted: needs one dimension, not the shape [2, 3]"),
        ("matrix.isclose(m, m![1, 2])", "matrix.isclose: the shapes [2, 3] and [2] do not fit together"),
        ("matrix.isclose(m, 1, atol=-1)", "matrix.isclose: a tolerance must be 0 or more"),
        ("matrix.isclose(m, 1, rtol=nan)", "matrix.isclose: a tolerance must be 0 or more"),
    ],
)
def test_an_operation_without_a_result_stops_the_program(tmp_path: Path, line: str, message: str) -> None:
    source = f"""
import std.numbers.matrix as matrix

fn main() -> None:
    let zero = 0.0
    let nan = float64(zero / zero)
    let parts: list[Matrix[float64]] = []
    let m = m![[1, 2, 3], [4, 5, 6]]
    let deep = matrix.zeros([{", ".join("1" * 32)}])
    print('start')
    print({line})
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stdout) == (1, "start\n"), result.stderr
    assert result.stderr.startswith(f"Runtime error: {message}")


def test_optimized_shapes(tmp_path: Path) -> None:
    source = """
import std.numbers.matrix as matrix

fn main() -> None:
    let row = matrix.arange(0, 50, 1)
    let table = matrix.stack([row, row + 1], 0).repeat(20, 0)
    print(table.shape())
    print(matrix.concatenate([table, table.flip(1)], 1).sum())
    print(table.unique().searchsorted(m![25, 49.5]))
"""
    run_with_asan(tmp_path, source, "[40, 50]\n100000\n[25, 50]\n", optimize=True)
