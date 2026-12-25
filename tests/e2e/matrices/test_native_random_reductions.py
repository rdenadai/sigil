"""Random products, transpositions and reductions of matrices, compared with a plain Python model.

Coverage program: docs/examples/02-intermediate/24c-matrix-products.sl.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from contextlib import suppress
from ctypes import c_float
from itertools import product, zip_longest
from math import prod
from pathlib import Path

import pytest

from tests.e2e.matrices.test_native_random_matrices import Model, nested
from tests.e2e.matrices.test_native_random_operators import LIMITS, NUMBERS, Problem, rows, text
from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = E2E_SKIP

VALUES = {**NUMBERS, "bool": [True, False, True]}


def add(kind: str, total: float, value: float) -> float:
    """Add as the element type does: with a check for integers, and with one rounding for float32."""
    result = total + value
    if kind in LIMITS and not -LIMITS[kind] <= result < LIMITS[kind]:
        raise Problem("Overflow")
    return c_float(result).value if kind == "float32" else result


def total(kind: str, values: list, start: float) -> float:
    for value in values:
        start = add(kind, start, value)
    return start


def multiplied(kind: str, values: list) -> float:
    result = 1 if kind in LIMITS else 1.0
    for value in values:
        result *= value
        add(kind, 0, result)
        result = c_float(result).value if kind == "float32" else result
    return result


def mean(kind: str, values: list) -> float:
    result = total("float64" if kind in LIMITS else kind, values, 0.0) / len(values)
    return c_float(result).value if kind == "float32" else result


def extreme(choose: Callable) -> Callable[[str, list], float]:
    return lambda _, values: math.nan if any(map(math.isnan, values)) else choose(values)


REDUCTIONS: dict[str, Callable[[str, list], float]] = {
    "sum": lambda kind, values: total(kind, values, 0 if kind in LIMITS else 0.0),
    "prod": multiplied,
    "mean": mean,
    "min": extreme(min),
    "max": extreme(max),
    "argmin": lambda kind, values: next(
        at for at, value in enumerate(values) if value == REDUCTIONS["min"](kind, values) or math.isnan(value)
    ),
    "argmax": lambda kind, values: next(
        at for at, value in enumerate(values) if value == REDUCTIONS["max"](kind, values) or math.isnan(value)
    ),
}
MASKS: dict[str, Callable[[str, list], float]] = {
    "all": lambda _, values: all(values),
    "any": lambda _, values: any(values),
}


def result_kind(name: str, kind: str) -> str:
    if name.startswith("arg"):
        return "int64"
    return "float64" if name == "mean" and kind in LIMITS else kind


def reduced(name: str, model: Model, axis: int) -> Model:
    shape = [1 if at == axis else length for at, length in enumerate(model.shape)]
    cells = []
    for index in product(*map(range, shape)):
        column = [model.cells[model.offset((*index[:axis], at, *index[axis + 1 :]))] for at in range(model.shape[axis])]
        cells.append({**REDUCTIONS, **MASKS}[name](model.kind, column))
    return Model(result_kind(name, model.kind), shape, cells)


def matmul(left: Model, right: Model) -> Model:
    a = left.shape if len(left.shape) > 1 else [1, *left.shape]
    b = right.shape if len(right.shape) > 1 else [*right.shape, 1]
    batches = [max(pair) if 0 not in pair else 0 for pair in zip_longest(a[-3::-1], b[-3::-1], fillvalue=1)][::-1]
    cells = []
    for index in product(*map(range, [*batches, a[-2], b[-1]])):
        *batch, row, column = index
        first, second = (
            [
                0 if length == 1 else at
                for at, length in zip(batch[len(batch) - len(side) + 2 :], side[:-2], strict=True)
            ]
            for side in (a, b)
        )
        value: float = 0 if left.kind in LIMITS else 0.0
        for k in range(a[-1]):
            x = left.cells[Model(left.kind, a, left.cells).offset((*first, row, k))]
            y = right.cells[Model(right.kind, b, right.cells).offset((*second, k, column))]
            term = add(left.kind, 0, x * y)
            value = add(left.kind, value, term)
        cells.append(value)
    ends = ([a[-2]] if len(left.shape) > 1 else []) + ([b[-1]] if len(right.shape) > 1 else [])
    return Model(left.kind, [*batches, *ends], cells)


def transposed(model: Model) -> Model:
    shape = model.shape[::-1]
    return Model(model.kind, shape, [model.cells[model.offset(index[::-1])] for index in product(*map(range, shape))])


class Program:
    def __init__(self, seed: int) -> None:
        self.random = random.Random(seed)
        self.lines: list[str] = []
        self.expected: list[str] = []

    def matrix(self, kind: str, shape: list[int]) -> Model:
        """Declare the variable for a new matrix, which has the number of its line as a name."""
        model = Model(kind, shape, [self.random.choice(VALUES[kind]) for _ in range(prod(shape))])
        written = [str(cell).lower() if kind == "bool" else text(cell) for cell in model.cells]
        source = (
            f"m!{nested(shape, written)}" if written and shape else f"matrix.full({shape}, {''.join(written) or 0})"
        )
        self.lines.append(f"    let v{len(self.lines)}: Matrix[{kind}] = {source}")
        return model

    def show(self, expression: str, model: Model) -> None:
        self.lines.append(f"    print({expression})")
        if model.kind == "bool":
            self.expected.append(nested(model.shape, [str(cell).lower() for cell in model.cells], "\n"))
        else:
            self.expected.append(rows(model))

    def step(self) -> None:
        kind = self.random.choice(list(VALUES))
        size = self.random.choice
        if kind == "bool" or self.random.random() < 0.6:
            shape = [size([0, 1, 2, 3, 3]) for _ in range(size([0, 1, 2, 2, 3]))]
            if kind == "bool" and 0 in shape:
                return
            model = self.matrix(kind, shape)
            name = f"v{len(self.lines) - 1}"
            self.show(f"{name}.transpose()", transposed(model))
            for reduction, reduce in (MASKS if kind == "bool" else REDUCTIONS).items():
                with suppress(Problem, ValueError, ZeroDivisionError, StopIteration):
                    whole = Model(result_kind(reduction, kind), [], [reduce(kind, model.cells)])
                    self.show(f"{name}.{reduction}()", whole)
                for axis in range(len(shape)):
                    with suppress(Problem, ValueError, ZeroDivisionError, StopIteration):
                        self.show(f"{name}.{reduction}({axis})", reduced(reduction, model, axis))
            return
        inner = size([0, 1, 2, 3, 3])
        batches = [size([1, 2, 2, 0]) for _ in range(size([0, 0, 1, 2]))]
        left, right = (
            [1 if self.random.random() < 0.3 else length for length in batches[self.random.randrange(3) :]]
            for _ in range(2)
        )
        a = self.matrix(kind, [inner] if size([0, 0, 1]) else [*left, size([0, 1, 2, 3]), inner])
        b = self.matrix(kind, [inner] if size([0, 0, 1]) else [*right, inner, size([0, 1, 2, 3])])
        first, second = f"v{len(self.lines) - 2}", f"v{len(self.lines) - 1}"
        with suppress(Problem):
            result = matmul(a, b)
            second = size([second, second, f"{second}.copy()", f"{second}.transpose().transpose()"])
            self.show(f"{first}.matmul({second})", result)
            self.lines.append(f"    print(matrix.matmul({first}, {second}))")
            self.expected.append(f"Ok({rows(result)})")


@pytest.mark.parametrize("seed", range(6))
def test_random_products_and_reductions_match_the_model(tmp_path: Path, seed: int) -> None:
    program = Program(seed)
    for _ in range(25):
        program.step()
    source = "\n".join(["import std.numbers.matrix as matrix", "", "fn main() -> None:", *program.lines, ""])
    run_with_asan(tmp_path, source, "\n".join([*program.expected, ""]))
