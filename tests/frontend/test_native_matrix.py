"""Check native matrix literals, broadcasting, ownership and text."""

from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_broadcasts_and_preserves_matrix_values(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn matrix(number: int32) -> Matrix[int32]:
    return m![[number, 2], [3, 4]]

fn main():
    let initial = matrix(1)
    let alias = initial
    let changed = initial + m![[10], [20]]
    print(changed)
    print(initial)
    print(alias is initial)
    print(alias == matrix(1))
    print(matrix(1) / 2)
    let flags: Matrix[bool] = m![true, false, true]
    print(flags)
    print(m![])
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(matrices=True))
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "[[11, 12],\n [23, 24]]\n[[1, 2],\n [3, 4]]\ntrue\ntrue\n[[0.5, 1],\n [1.5, 2]]\n[true, false, true]\n[]\n",
        "",
    )


@pytest.mark.e2e
def test_native_linalg_preserves_result_precision_and_error_ownership(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.numbers.linalg as linalg
from std.numbers.linalg import LinalgError, solve

fn narrow(a: Matrix[float32], b: Matrix[float32]) -> Result[Matrix[float32], LinalgError]:
    return solve(b=b, a=a)

fn main() -> Result[None, Error]:
    let diagonal: Matrix[float32] = m![[2, 0], [0, 4]]
    let bills: Matrix[float32] = m![6, 8]
    let exact = try narrow(diagonal, bills)
    print(exact.dtype())
    print(exact)
    let wide: Matrix[float64] = m![6, 8]
    print((try linalg.solve(diagonal, wide)).dtype())
    let singular: Matrix[float32] = m![[1, 2], [2, 4]]
    match narrow(singular, bills):
        Ok(value) => print(value)
        Err(problem) => print(problem.message)
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(matrices=True))
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "float32\n[3, 2]\nfloat64\nlinalg.solve: the matrix is singular, so there is no single answer\n",
        "",
    )


@pytest.mark.e2e
def test_matrix_literals_take_the_element_type_of_the_expression(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn either(flag: bool) -> Union[Matrix[int32], string]:
    return flag ? m![1] : 'empty'

fn offset() -> Matrix[int32]:
    return 1 + (m![2] * 3)

fn main() -> None:
    let a: Matrix[int32] = m![1]
    print(any(a, offset()) == a)
    print(either(true))
    print(offset())
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(matrices=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "any(true, false)\n[1]\n[7]\n", "")
