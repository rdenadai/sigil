"""Random comparisons, choices, mathematics and rearrangements of matrices, compared with a plain Python model.

Coverage program: docs/examples/02-intermediate/24d-matrix-masks.sl and 24e-matrix-shapes.sl.
"""

from __future__ import annotations

import math
import operator
import random
from bisect import bisect_left
from collections.abc import Callable, Iterator
from contextlib import suppress
from ctypes import c_float
from itertools import permutations, product, zip_longest
from math import prod
from pathlib import Path

import pytest

from tests.e2e.matrices.test_native_random_matrices import Model, nested
from tests.e2e.matrices.test_native_random_operators import LIMITS, NUMBERS, Problem, rows, text
from tests.e2e.matrices.test_native_random_reductions import add
from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = E2E_SKIP

VALUES = {**NUMBERS, "bool": [True, False]}
FLOATS = ("float32", "float64")
COMPARISONS: dict[str, Callable] = {
    "equal": operator.eq,
    "not_equal": operator.ne,
    "less": operator.lt,
    "less_equal": operator.le,
    "greater": operator.gt,
    "greater_equal": operator.ge,
}
# Each function with values where it has a result.
FUNCTIONS: dict[str, tuple[Callable[[float], float], bool]] = {
    **{name: (getattr(math, name), False) for name in ("exp", "expm1", "sin", "cos", "tan", "atan")},
    **{name: (getattr(math, name), True) for name in ("sqrt", "log", "log2", "log10", "log1p")},
    **{name: (lambda x, name=name: math.copysign(getattr(math, name)(x), x), False) for name in ("floor", "ceil", "trunc")},
    "round": (lambda x: math.copysign(round(x), x), False),
}  # fmt: skip


def shown(model: Model) -> str:
    if model.kind == "bool":
        return nested(model.shape, [str(bool(cell)).lower() for cell in model.cells], "\n")
    return rows(model)


def broadcast(kind: str, apply: Callable, *operands: Model) -> Model:
    """Apply a function to the elements that broadcasting brings together."""
    shape: list[int] = []
    for operand in operands:
        pairs = list(zip_longest(reversed(shape), reversed(operand.shape), fillvalue=1))[::-1]
        if any(one != other and 1 not in (one, other) for one, other in pairs):
            raise Problem("Shape")
        shape = [other if one == 1 else one for one, other in pairs]
    cells = []
    for index in product(*map(range, shape)):
        values = []
        for operand in operands:
            own = index[len(index) - len(operand.shape) :]
            place = tuple(0 if length == 1 else at for at, length in zip(own, operand.shape, strict=True))
            values.append(operand.cells[operand.offset(place)])
        cells.append(apply(*values))
    return Model(kind, shape, cells)


def lines_of(model: Model, axis: int) -> list[list[int]]:
    """Return the positions of the elements of each line along an axis."""
    others = [range(1) if at == axis else range(length) for at, length in enumerate(model.shape)]
    return [
        [model.offset((*index[:axis], at, *index[axis + 1 :])) for at in range(model.shape[axis])]
        for index in product(*others)
    ]


def along(kind: str, model: Model, axis: int, apply: Callable[[list], list]) -> Model:
    """Replace each line along an axis."""
    cells = list(model.cells)
    for line in lines_of(model, axis):
        for position, value in zip(line, apply([model.cells[at] for at in line]), strict=True):
            cells[position] = value
    return Model(kind, model.shape, cells)


def spread(kind: str, values: list, ddof: int, *, root: bool) -> float:
    if len(values) <= ddof:
        raise Problem("Size")
    middle, total = 0.0, 0.0
    for value in values:
        middle += value
    middle /= len(values)
    for value in values:
        total += (value - middle) * (value - middle)
    result = total / (len(values) - ddof)
    result = math.sqrt(result) if root else result
    return c_float(result).value if kind == "float32" else result


def running(kind: str, *, product_of: bool) -> Callable[[list], list]:
    def run(values: list) -> list:
        totals = values[:1]
        for value in values[1:]:
            if product_of:
                add(kind, 0, totals[-1] * value)
                result = totals[-1] * value
                totals.append(c_float(result).value if kind == "float32" else result)
            else:
                totals.append(add(kind, totals[-1], value))
        return totals

    return run


class Program:
    def __init__(self, seed: int) -> None:
        self.random = random.Random(seed)
        self.lines: list[str] = []
        self.expected: list[str] = []

    def matrix(self, kind: str, shape: list[int], values: list | None = None) -> tuple[str, Model]:
        """Declare a variable for a new matrix."""
        model = Model(kind, shape, [self.random.choice(values or VALUES[kind]) for _ in range(prod(shape))])
        written = [str(cell).lower() if kind == "bool" else text(cell) for cell in model.cells]
        blank = "false" if kind == "bool" else "0"
        name = f"v{len(self.lines)}"
        source = (
            f"m!{nested(shape, written)}" if written and shape else f"matrix.full({shape}, {''.join(written) or blank})"
        )
        self.lines.append(f"    let {name}: Matrix[{kind}] = {source}")
        return name, model

    def show(self, expression: str, make: Callable[[], Model]) -> None:
        """Print a value, unless the model has no result for it."""
        with suppress(Problem):
            self.expected.append(shown(make()))
            self.lines.append(f"    print({expression})")

    def shape(self) -> list[int]:
        """Return a shape that often fits the others."""
        size = self.random.choice
        return [size(sizes) for sizes in ([0, 1, 2], [1, 3], [1, 2, 2])[self.random.randrange(4) :]]

    def pairs(self, kind: str) -> None:
        (first, a), (second, b), (mask, chosen), (other, others) = (
            self.matrix(part, self.shape()) for part in (kind, kind, "bool", "bool")
        )
        if self.random.random() < 0.4:
            value = self.random.choice(NUMBERS[kind])
            second, b = text(value), Model(kind, [], [value])
        for name, compare in COMPARISONS.items():
            self.show(f"matrix.{name}({first}, {second})", lambda compare=compare: broadcast("bool", compare, a, b))
        self.show(f"matrix.minimum({first}, {second})", lambda: broadcast(kind, min, a, b))
        self.show(f"matrix.maximum({first}, {second})", lambda: broadcast(kind, max, a, b))
        self.show(
            f"matrix.where({mask}, {first}, {second})",
            lambda: broadcast(kind, lambda m, x, y: x if m else y, chosen, a, b),
        )
        self.show(f"{mask}.both({other})", lambda: broadcast("bool", operator.and_, chosen, others))
        self.show(f"{mask}.either({other})", lambda: broadcast("bool", operator.or_, chosen, others))
        self.show(f"{mask}.negated()", lambda: broadcast("bool", operator.not_, chosen))

    def single(self, kind: str) -> None:
        name, model = self.matrix(kind, self.shape())
        low, high = sorted(self.random.choices(NUMBERS[kind], k=2))
        self.show(
            f"{name}.clip({text(low)}, {text(high)})",
            lambda: broadcast(kind, lambda x: low if x < low else high if x > high else x, model),
        )
        for axis in range(len(model.shape)):
            for method, is_product in (("cumsum", False), ("cumprod", True)):
                run = running(kind, product_of=is_product)
                self.show(f"{name}.{method}({axis})", lambda run=run, axis=axis: along(kind, model, axis, run))
            self.show(f"{name}.sort({axis})", lambda axis=axis: along(kind, model, axis, sorted))
            order = lambda line: sorted(range(len(line)), key=line.__getitem__)  # noqa: E731
            self.show(f"{name}.argsort({axis})", lambda axis=axis: along("int64", model, axis, order))
        result = "float32" if kind == "float32" else "float64"
        ddof = self.random.randrange(2)
        for method in ("var", "std"):
            root = method == "std"
            self.show(
                f"{name}.{method}(ddof={ddof})",
                lambda root=root: Model(result, [], [spread(kind, model.cells, ddof, root=root)]),
            )
            for axis in range(len(model.shape)):
                shape = [1 if at == axis else length for at, length in enumerate(model.shape)]
                self.show(
                    f"{name}.{method}({axis}, {ddof})",
                    lambda axis=axis, root=root, shape=shape: Model(
                        result,
                        shape,
                        [
                            spread(kind, [model.cells[at] for at in line], ddof, root=root)
                            for line in lines_of(model, axis)
                        ],
                    ),
                )
        axes = self.random.choice(list(permutations(range(len(model.shape)))))
        shape = [model.shape[axis] for axis in axes]
        moved = [
            model.cells[model.offset(tuple(index[axes.index(axis)] for axis in range(len(axes))))]
            for index in product(*map(range, shape))
        ]
        self.show(f"{name}.permute_axes({list(axes)})", lambda: Model(kind, shape, moved))
        flat = self.random.choice([[len(model.cells)], [1, len(model.cells), 1], model.shape[::-1]])
        self.show(f"{name}.reshape({flat})", lambda: Model(kind, flat, model.cells))
        for target in ("int8", "int32", "int64", *FLOATS):
            if all(cell == int(cell) for cell in model.cells) or target in FLOATS:
                convert = float if target in FLOATS else int
                changed = Model(target, model.shape, [convert(cell) for cell in model.cells])
                self.lines.append(f"    print({name}.convert[{target}]())")
                self.expected.append(f"Ok({shown(changed)})")

    def shapes(self, kind: str) -> None:
        shape = self.shape()
        name, model = self.matrix(kind, shape)
        rank = len(shape)

        def pick(kind: str, shape: list[int], place: Callable[[tuple], tuple]) -> Callable[[], Model]:
            """Return a model whose element at each index is the one at another index of the source."""
            cells = [model.cells[model.offset(place(index))] for index in product(*map(range, shape))]
            return lambda: Model(kind, shape, cells)

        new = self.random.randrange(rank + 1)
        self.show(f"{name}.expand_dims({new})", lambda: Model(kind, [*shape[:new], 1, *shape[new:]], model.cells))
        for axis in range(rank):
            before, length, after = shape[:axis], shape[axis], shape[axis + 1 :]
            replaced = lambda index, at, axis=axis: (*index[:axis], at, *index[axis + 1 :])  # noqa: E731
            self.show(f"{name}.flip({axis})", pick(kind, shape, lambda i: replaced(i, length - 1 - i[axis])))
            count = self.random.randrange(4)
            wide = [*before, length * count, *after]
            self.show(f"{name}.repeat({count}, {axis})", pick(kind, wide, lambda i: replaced(i, i[axis] // count)))
            if length == 1:
                self.show(f"{name}.squeeze({axis})", lambda: Model(kind, [*before, *after], model.cells))
            longer = [*before, self.random.randrange(3), *after]
            other, others = self.matrix(kind, longer)
            parts = [(name, model), (other, others), (name, model)]
            joined = [
                next(part.cells[part.offset(replaced(index, at))] for part, at in self.places(parts, axis, index[axis]))
                for index in product(*map(range, [*before, 2 * length + longer[axis], *after]))
            ]
            self.show(
                f"matrix.concatenate([{name}, {other}, {name}], {axis})",
                lambda: Model(kind, [*before, 2 * length + longer[axis], *after], joined),
            )
        twin, twins = self.matrix(kind, shape)
        deep = [*shape[:new], 2, *shape[new:]]
        stacked = [
            (model, twins)[index[new]].cells[model.offset((*index[:new], *index[new + 1 :]))]
            for index in product(*map(range, deep))
        ]
        self.show(f"matrix.stack([{name}, {twin}], {new})", lambda: Model(kind, deep, stacked))
        if rank == 2:
            short = min(shape)
            self.show(f"{name}.diagonal()", pick(kind, [short], lambda index: (index[0], index[0])))
        found = [index for index in product(*map(range, shape)) if model.cells[model.offset(index)]]
        self.show(
            f"{name}.nonzero()", lambda: Model("int64", [len(found), rank], [at for index in found for at in index])
        )
        if kind != "bool":
            values = sorted(set(model.cells))
            self.show(f"{name}.unique()", lambda: Model(kind, [len(values)], values))
            places = [bisect_left(values, cell) for cell in twins.cells]
            self.show(f"{name}.unique().searchsorted({twin})", lambda: Model("int64", shape, places))

    @staticmethod
    def places(parts: list[tuple[str, Model]], axis: int, at: int) -> Iterator[tuple[Model, int]]:
        """Yield first the matrix of a concatenation that holds a position, and the position in it."""
        for _, part in parts:
            if at < part.shape[axis]:
                yield part, at
            at -= part.shape[axis]

    def ranges(self, kind: str) -> None:
        start, stop, step = self.random.choices(NUMBERS[kind], k=3)
        if step:
            # The numbers of the model are small and exact, so its arithmetic has no rounding.
            count = max(0, math.ceil((stop - start) / step))
            cells = [start + index * step for index in range(count)]
            written = ", ".join(map(text, (start, stop, step)))
            self.show(f"matrix.arange[{kind}]({written})", lambda: Model(kind, [count], cells))

    def functions(self, kind: str) -> None:
        shape = self.shape()
        some, a = self.matrix(kind, shape)
        above, b = self.matrix(kind, shape, [0.25, 0.5, 1.0, 1.75, 2.5, 8.0])

        def rounded(apply: Callable) -> Callable:
            return lambda *values: c_float(apply(*values)).value if kind == "float32" else apply(*values)

        for name, (apply, positive) in FUNCTIONS.items():
            variable, model = (above, b) if positive else (some, a)
            self.show(
                f"{variable}.{name}()",
                lambda apply=apply, model=model: broadcast(kind, rounded(apply), model),
            )
        self.show(f"{above}.pow(1.5)", lambda: broadcast(kind, rounded(lambda x: math.pow(x, 1.5)), b))
        self.show(f"matrix.atan2({some}, {above})", lambda: broadcast(kind, rounded(math.atan2), a, b))


@pytest.mark.parametrize("seed", range(6))
def test_random_elements_match_the_model(tmp_path: Path, seed: int) -> None:
    program = Program(seed)
    for kind in (*LIMITS, *FLOATS):
        program.pairs(kind)
        program.pairs(kind)
        program.single(kind)
        program.single(kind)
        program.shapes(kind)
        program.shapes(kind)
        program.ranges(kind)
        program.ranges(kind)
        if kind in FLOATS:
            program.functions(kind)
    program.shapes("bool")
    source = "\n".join(["import std.numbers.matrix as matrix", "", "fn main() -> None:", *program.lines, ""])
    run_with_asan(tmp_path, source, "\n".join([*program.expected, ""]))
