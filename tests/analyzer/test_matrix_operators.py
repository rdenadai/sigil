"""Types of arithmetic on matrices.

Coverage program: docs/examples/02-intermediate/24b-matrix-arithmetic.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.test_matrix_types import body, errors
from tests.cli.std_modules import analyze

BEFORE = (
    "let i: Matrix[int32] = m![[1, 2], [3, 4]]",
    "let f = m![1.5, 2.5]",
    "let mask: Matrix[bool] = m![true, false]",
    "let n: int32 = 3",
)


@pytest.mark.parametrize(
    "line",
    [
        "let a: Matrix[int32] = i + i * 2 - 1",
        "let a: Matrix[int32] = 1 - i",
        "let a: Matrix[int32] = n * i + n",
        "let a: Matrix[float64] = i / i",
        "let a: Matrix[float64] = i / 2",
        "let a: Matrix[float64] = 2 / i",
        "let a: Matrix[float64] = f * 2 + 0.5",
        "let a: Matrix[float64] = f * (n > 0 ? 1.0 : -1.0)",
        "let a: Result[Matrix[float64], MatrixError] = matrix.add(f, n > 0 ? 1 : -1)",
        # A literal takes its element type from the other operand, or else from the expected type.
        "let a: Matrix[int32] = i + m![1, 2]",
        "let a: Matrix[int32] = m![1, 2] + i",
        "let a: Matrix[float64] = m![1, 2] / i",
        "let a: Matrix[float32] = m![1, 2] * 2",
        "let a: Matrix[int8] = m![1, 2] + m![3, 4]",
        "let a: Matrix[int8] = m![1, 2] * 2 + m![3, 4]",
        "let a: Option[Matrix[int8]] = m![1, 2] + 1",
        "let a = m![1, 2] + 1\n    let b: Matrix[float64] = a",
        "i += 1",
        "i *= m![1, 2]",
        "f /= f + 1",
        "let a: Matrix[int32] = i.negate().abs()",
        "let a: Result[Matrix[int32], MatrixError] = matrix.add(i, i)",
        "let a: Result[Matrix[int32], MatrixError] = matrix.multiply(m![1, 2], i)",
        "let a: Result[Matrix[float64], MatrixError] = matrix.divide(i, m![1, 2])",
        "let a: Result[Matrix[float64], MatrixError] = matrix.divide[int32](i, i)",
        "let a: Result[Matrix[float64], MatrixError] = matrix.subtract(b=f, a=f)",
        "let a: Result[Matrix[int32], MatrixError] = matrix.matmul(i, m![1, 2])",
        "let a: Matrix[int32] = i.matmul(m![1, 2]).transpose()",
        "let a: int32 = i.sum() + i.min() + i.prod()",
        "let a: float64 = i.mean() + f.max()",
        "let a: int64 = f.argmin() + i.argmax()",
        "let a: Matrix[float64] = i.mean(0) - f.sum(axis=0)",
        "let a: Matrix[int64] = f.argmin(n)",
        "let a: bool = mask.all() and not mask.any()",
        "let a: Matrix[bool] = matrix.less(i, 3).both(matrix.equal(i, i)).either(m![true, false]).negated()",
        "let a: Matrix[bool] = matrix.greater(f, f.mean())",
        "let a: Matrix[bool] = matrix.equal(mask, true)",
        "let a: Matrix[int32] = matrix.minimum(i + 1, m![1, 2])",
        "let a: Matrix[int32] = matrix.where(mask, 0, i)",
        "let a: Matrix[int8] = matrix.where(mask, m![1, 2], 0)",
        "let a: Matrix[float64] = matrix.where(mask, 1, 0)",
        "let a: Matrix[int32] = matrix.where(mask, n, 0)",
        "let a: Matrix[float64] = matrix.atan2(f, 1).pow(2).clip(0, 1).sqrt()",
        "let a: Result[Matrix[int32], MatrixError] = matrix.add(1, i)",
        "let a: Result[Matrix[int8], MatrixError] = matrix.add(m![1], m![2])",
        "let a: float64 = i.var() + i.std(ddof=1)",
        "let a: Matrix[float64] = i.var(0) + i.std(ddof=1, axis=0)",
        "let a: float64 = i.median() + i.quantile(0.5)",
        "let a: Matrix[float64] = i.median(0) + i.quantile(axis=0, part=0.5) + i.quantile(1, 0)",
        "let a: Matrix[int32] = i.reshape([4]).cumsum(0).sort(axis=0).permute_axes([0])",
        "let a: Matrix[int64] = f.argsort(0)",
        "let a: Result[Matrix[int8], MatrixError] = i.convert[int8]()",
        "let a: Result[Matrix[int32], MatrixError] = mask.convert[int32]()",
        "const c = m![2, 1]\n    print(c.sort(0))",
        "let a: Matrix[bool] = mask.any(axis=0).transpose()",
        "let a: Matrix[float64] = matrix.arange(0, 1, 0.5)",
        "let a: Matrix[int32] = matrix.arange(0, n, 2)",
        "let a: Matrix[float32] = matrix.linspace(0, 1, 5)",
        "let a = matrix.eye[bool](2).both(mask)",
        "let a: Matrix[int32] = matrix.concatenate([m![1], i, i + 1], 0)",
        "let a: Matrix[int8] = matrix.stack([m![1], m![2]], axis=0)",
        "let a: Matrix[bool] = matrix.stack([mask, mask], 0).flip(0).repeat(2, axis=1)",
        "let a: Matrix[bool] = matrix.isclose(f, 1, atol=0.5)",
        "let a: Matrix[int64] = mask.nonzero().expand_dims(0).squeeze(0)",
        "let a: Matrix[int64] = i.diagonal().unique().searchsorted(m![1, 2])",
    ],
)
def test_valid_operations(tmp_path: Path, line: str) -> None:
    analyze(tmp_path, body(*BEFORE, line))


@pytest.mark.parametrize(
    ("line", "code", "text"),
    [
        ("i + f", "E0300", "between Matrix[int32] and Matrix[float64]"),
        ("f * n", "E0300", "Both operands need the same element type"),
        ("i + 0.5", "E0300", "Cannot use float32 as an element of Matrix[int32]"),
        ("i + 3000000000", "E0380", "out of range for int32"),
        ("f + 9007199254740993", "E0380", "cannot hold 9007199254740993 exactly"),
        ("f + (true ? 1 : 9007199254740993)", "E0380", "cannot hold 9007199254740993 exactly"),
        ("i / 0", "E0380", "Division by zero"),
        ("mask + mask", "E0300", "Arithmetic needs numbers"),
        ("mask * true", "E0300", "Arithmetic needs numbers"),
        ("f + 'x'", "E0300", "Arithmetic needs numbers"),
        ("f + [1.0, 2.0]", "E0300", "Arithmetic needs numbers"),
        ("i // 2", "E0300", "The operators of a matrix are"),
        ("f ** 2", "E0300", "The operators of a matrix are"),
        ("i < i", "E0300", "`less` of `std.numbers.matrix` compares the elements and returns a mask"),
        ("i >= 2", "E0300", "`greater_equal` of `std.numbers.matrix`"),
        ("-f", "E0300", "Use `m.negate()`"),
        ("any(f, f) + f", "E0300", "before the junction holds it"),
        ("m![1, 2] + m![1, 2, 3]", "E0398", "The shapes [2] and [3] do not fit together"),
        ("m![[1], [2]] * m![1, 2, 3] - m![[1, 2]]", "E0398", "The shapes [2, 3] and [1, 2]"),
        ("mask.negate()", "E0300", "matrix.negate needs numbers"),
        ("matrix.add(mask, mask)", "E0300", "matrix.add needs numbers"),
        ("matrix.matmul(mask, mask)", "E0300", "matrix.matmul needs numbers"),
        ("mask.sum()", "E0300", "matrix.sum needs numbers"),
        ("mask.matmul(mask)", "E0300", "matrix.matmul needs numbers"),
        ("i.all()", "E0300", "matrix.all needs a mask, not Matrix[int32]"),
        ("i.matmul(f)", "E0307", "expects Matrix[int32], got Matrix[float64]"),
        ("i.sum(1.5)", "E0307", "expects int64"),
        ("i.sum(0, 1)", "E0306", "'sum' expects 1 arguments, got 2"),
        ("i.sum(rows=1)", "E0363", "Unknown argument 'rows'"),
        ("i.transpose(1)", "E0306", "expects no arguments"),
        ("matrix.less(i, f)", "E0307", "expects Matrix[int32], got Matrix[float64]"),
        ("matrix.less(i, 1.5)", "E0300", "Cannot use float32 as an element of Matrix[int32]"),
        ("matrix.less(f, n)", "E0300", "Cannot use int32 with Matrix[float64]"),
        ("matrix.less(mask, mask)", "E0300", "matrix.less needs numbers, not Matrix[bool]"),
        ("matrix.less(1, 2)", "E0373", ""),
        ("matrix.less(i)", "E0306", "missing 'b'"),
        ("matrix.where(i, 1, 2)", "E0307", "expects Matrix[bool]"),
        ("matrix.where(mask, 1, true)", "E0300", ""),
        ("matrix.is_nan(i)", "E0300", "matrix.is_nan needs floats, not Matrix[int32]"),
        ("matrix.matmul(i, 2)", "E0307", ""),
        ("i.sqrt()", "E0300", "`try m.convert[float64]()`"),
        ("i.pow(2)", "E0300", "matrix.pow needs floats"),
        ("i.both(i)", "E0300", "matrix.both needs a mask"),
        ("i.clip(0.5, 2)", "E0300", "Cannot use float32 as an element"),
        ("i.convert()", "E0372", "needs the new element type"),
        ("i.convert[bool]()", "E0307", "Use `matrix.not_equal(m, 0)`"),
        ("i.convert[string]()", "E0307", "cannot turn int32 into string"),
        ("i.std(0, 1, 2)", "E0306", ""),
        ("i.quantile()", "E0306", "part"),
        ("i.quantile(axis=0)", "E0306", "part"),
        ("i.quantile(0.5, 0, 1)", "E0306", ""),
        ("i.median(0, 1)", "E0306", ""),
        ("matrix.less(i, 1).median()", "E0300", "needs numbers"),
        ("i.sort()", "E0306", ""),
        ("matrix.less(m![1, 2], m![1, 2, 3])", "E0398", "The shapes [2] and [3]"),
        ("matrix.where(m![true, false], 1, m![1, 2, 3])", "E0398", "The shapes [2] and [3]"),
        ("m![[1, 2]].matmul(m![1, 2, 3])", "E0398", "The shapes [1, 2] and [3]"),
        ("matrix.matmul(m![1, 2], m![[1, 2]])", "E0398", "The shapes [2] and [1, 2]"),
        ("matrix.arange[bool](0, 1, 1)", "E0300", "matrix.arange needs numbers, not Matrix[bool]"),
        ("matrix.arange[int32](0, 1.5, 1)", "E0300", "Cannot use float32 as an element of Matrix[int32]"),
        ("matrix.linspace[int32](0, 1, 2)", "E0300", "matrix.linspace needs floats, not Matrix[int32]"),
        ("matrix.isclose(i, i)", "E0300", "matrix.isclose needs floats, not Matrix[int32]"),
        ("matrix.concatenate([i, f], 0)", "E0", ""),
        ("mask.unique()", "E0300", "matrix.unique needs numbers"),
        ("i.searchsorted(f)", "E0307", "expects Matrix[int32], got Matrix[float64]"),
        ("matrix.isclose(m![1, 2], m![1, 2, 3])", "E0398", "The shapes [2] and [3]"),
        ("matrix.divide[int32, float64](i, i)", "E0372", "expects 1 type argument(s), got 2"),
    ],
)
def test_invalid_operations(tmp_path: Path, line: str, code: str, text: str) -> None:
    found = errors(tmp_path, body(*BEFORE, f"print({line})"))
    assert found.startswith(code) and text in found


@pytest.mark.parametrize("line", ["i /= 2", "n += i", "i += f", "mask += mask"])
def test_a_compound_assignment_keeps_the_type_of_the_target(tmp_path: Path, line: str) -> None:
    assert "E0300" in errors(tmp_path, body(*BEFORE, line))


def test_a_generic_element_type_has_no_arithmetic(tmp_path: Path) -> None:
    source = "fn twice[T](m: Matrix[T]) -> Matrix[T]:\n    return m + m\n\nfn main() -> None:\n    print(1)\n"
    assert "T can be bool" in errors(tmp_path, source)
