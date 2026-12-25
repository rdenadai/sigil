"""Matrices in pure functions. See docs/examples/02-intermediate/24-matrices.sl."""

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import errors

HEADER = """\
import std.numbers.matrix as matrix
from std.numbers.matrix import MatrixError
let shared: Matrix[int32] = m![1]
fn number() -> int32:
    print(1)
    return 1
"""


@pytest.mark.parametrize(
    ("function", "expected"),
    [
        ("pure fn f(x: Matrix[int32]) -> int64:\n    return x.size() + x.rank() + x.shape().get(0)\n", []),
        ("pure fn f(x: Matrix[int32]) -> Matrix[int32]:\n    let y = x.copy()\n    y.set([0], 5)\n    return y\n", []),
        (
            "pure fn f(n: int32) -> Matrix[int32]:\n    let y: Matrix[int32] = m![n]\n    y.set([0], n + 1)\n    return y\n",
            [],
        ),
        ("pure fn f(x: Matrix[int32]) -> string:\n    return `{x} {x == m![1]}`\n", []),
        ("pure fn f() -> Matrix[float64]:\n    return matrix.full([2, 2], 0.5)\n", []),
        (
            "pure fn f(x: Matrix[int32]) -> Result[list[int32], MatrixError]:\n"
            "    let items = try x.to_list()\n    items.append(3)\n    return Ok(items)\n",
            [],
        ),
        ("pure fn f() -> Result[Matrix[int32], MatrixError]:\n    return matrix.from_rows([[1], [2]])\n", []),
        # Arithmetic gives a new matrix, so a change of the result does not reach an operand.
        ("pure fn f(x: Matrix[int32]) -> Matrix[int32]:\n    let y = x + x\n    y.set([0], 5)\n    return y\n", []),
        ("pure fn f(x: Matrix[int32]) -> Matrix[int32]:\n    x += x\n    x.set([0], 5)\n    return x\n", []),
        ("pure fn f(x: Matrix[int32]) -> Matrix[int32]:\n    x *= 2\n    x.set([0], 5)\n    return x.negate()\n", []),
        ("pure fn f(x: Matrix[int32]) -> Result[Matrix[int32], MatrixError]:\n    return matrix.add(x, x)\n", []),
        ("pure fn f(x: Matrix[int32]) -> int32:\n    return x.matmul(x.transpose()).sum() + x.max(0).min()\n", []),
        ("pure fn f(x: Matrix[int32]) -> None:\n    let y = x.transpose()\n    y.set([0], 5)\n", []),
        ("pure fn f(x: Matrix[int32]) -> Result[Matrix[int32], MatrixError]:\n    return matrix.matmul(x, x)\n", []),
        ("pure fn f(x: Matrix[int32]) -> Matrix[int32]:\n    let y = x.sort(0)\n    y.set([0], 5)\n    return y\n", []),
        (
            "pure fn f(x: Matrix[int32]) -> Matrix[int32]:\n"
            "    let y = matrix.where(matrix.less(x, 5), x, 0)\n    y.set([0], 5)\n    return y.clip(0, 3)\n",
            [],
        ),
        (
            "pure fn f(x: Matrix[int32]) -> Matrix[int32]:\n"
            "    let y = matrix.concatenate([x, x.flip(0)], 0)\n    y.set([0], 5)\n    return y.unique()\n",
            [],
        ),
        ("pure fn f(x: Option[Matrix[int32]]) -> None:\n    x += 1\n    x?.set([0], 5)\n", []),
        ("pure fn f(x: Option[Matrix[int32]]) -> None:\n    x?.set([0], 5)\n", ["E0391"]),
        ("pure fn f() -> None:\n    shared += 1\n", ["E0390"]),
        ("pure fn f(x: Matrix[int32]) -> None:\n    if x == x:\n        x += 1\n    x.set([0], 5)\n", ["E0391"]),
        ("pure fn f(x: Matrix[int32]) -> None:\n    x.set([0], 5)\n", ["E0391"]),
        ("pure fn f(x: Matrix[int32]) -> None:\n    let y = x\n    y.set([0], 5)\n", ["E0391"]),
        ("pure fn f(x: Matrix[int32]) -> None:\n    let y = [x]\n    y.get(0).set([0], 5)\n", ["E0391"]),
        ("pure fn f() -> None:\n    shared.set([0], 5)\n", ["E0390"]),
        ("pure fn f() -> Matrix[int32]:\n    return m![number()]\n", ["E0390"]),
    ],
)
def test_a_pure_function_uses_a_matrix_as_it_uses_a_list(tmp_path: Path, function: str, expected: list[str]) -> None:
    program = HEADER + function + "fn main() -> None:\n    print(shared)\n"
    assert [code for code, _, _ in errors(tmp_path, program)] == expected
