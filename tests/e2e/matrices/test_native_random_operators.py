"""Random arithmetic on matrices, compared with a plain Python model of shapes and flat lists.

Coverage program: docs/examples/02-intermediate/24b-matrix-arithmetic.sl.
"""

from __future__ import annotations

import math
import operator
import random
import re
from contextlib import suppress
from ctypes import c_float
from decimal import Decimal
from itertools import product, zip_longest
from math import prod
from pathlib import Path

import pytest

from tests.e2e.matrices.test_native_random_matrices import Model, nested
from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = E2E_SKIP

LIMITS = {"int8": 1 << 7, "int32": 1 << 31, "int64": 1 << 63}
NUMBERS = {
    **{kind: [-3, -1, 0, 1, 2, 5] for kind in LIMITS},
    **{kind: [-1.5, -0.25, 0.0, 0.5, 1.0, 3.0, 4.0] for kind in ("float32", "float64")},
}
EXTREMES = {kind: [-limit, -1, 0, 1, 2, limit - 1] for kind, limit in LIMITS.items()}
OPERATORS = {"+": operator.add, "-": operator.sub, "*": operator.mul}
CHECKED = {"+": "add", "-": "subtract", "*": "multiply", "/": "divide"}


class Problem(Exception):
    """The operation has no result; the argument is the code of its `MatrixError`."""


def text(value: float, kind: str = "float64") -> str:
    """Write a number as `print` does, with the fewest digits that give the same value."""
    if isinstance(value, int):
        return str(value)
    if not math.isfinite(value):
        return str(value)
    written = repr(value)
    if kind == "float32":
        shorter = (f"{value:.{digits}g}" for digits in range(1, 10))
        written = next(form for form in shorter if c_float(float(form)).value == value)
    sign, digits, exponent = Decimal(written).normalize().as_tuple()
    exponent = len(digits) + int(exponent) - 1 if value else 0
    if exponent < -4 or exponent >= max(len(digits), 6):
        first, *others = map(str, digits)
        return "-" * sign + first + (f".{''.join(others)}" if others else "") + f"e{exponent:+03d}"
    return "-" * sign + re.sub(r"\.0*$", "", f"{abs(Decimal(written)):f}")


def rows(model: Model) -> str:
    return nested(model.shape, [text(cell, model.kind) for cell in model.cells], "\n")


def divide(left: float, right: float) -> float:
    if any(isinstance(value, int) and int(float(value)) != value for value in (left, right)):
        raise Problem("Conversion")
    if right != 0:
        return left / right
    if left == 0 or math.isnan(left):
        return math.nan
    return math.copysign(math.inf, left) * math.copysign(1.0, right)


def combine(sign: str, left: Model, right: Model) -> Model:
    """Apply an operator to every pair of elements that broadcasting brings together."""
    pairs = list(zip_longest(reversed(left.shape), reversed(right.shape), fillvalue=1))[::-1]
    if any(one != other and 1 not in (one, other) for one, other in pairs):
        raise Problem("Shape")
    shape = [other if one == 1 else one for one, other in pairs]
    cells = []
    for index in product(*map(range, shape)):
        x, y = (
            side.cells[
                side.offset(
                    tuple(
                        0 if length == 1 else at
                        for at, length in zip(index[len(index) - len(side.shape) :], side.shape, strict=True)
                    )
                )
            ]
            for side in (left, right)
        )
        value = divide(x, y) if sign == "/" else OPERATORS[sign](x, y)
        if left.kind in LIMITS and sign != "/" and not -LIMITS[left.kind] <= value < LIMITS[left.kind]:
            raise Problem("Overflow")
        # One float32 operation is the float64 one, rounded.
        cells.append(c_float(value).value if left.kind == "float32" else value)
    return Model("float64" if sign == "/" and left.kind in LIMITS else left.kind, shape, cells)


class Program:
    def __init__(self, seed: int) -> None:
        self.random = random.Random(seed)
        self.lines: list[str] = []
        self.expected: list[str] = []
        self.live: dict[str, Model] = {}

    def emit(self, line: str) -> None:
        self.lines.append(f"    {line}")

    def show(self, expression: str, model: Model) -> None:
        self.emit(f"print({expression})")
        self.expected.append(rows(model))

    def number(self, kind: str) -> tuple[str, Model]:
        value = self.random.choice(NUMBERS[kind])
        return (f"({text(value)})" if value < 0 else text(value)), Model(kind, [], [value])

    def matrix(self, kind: str, values: dict[str, list]) -> tuple[str, Model]:
        """Write a new matrix with a shape that often fits the others."""
        shape = [self.random.choice(sizes) for sizes in ([0, 1, 2], [1, 3], [1, 2])[self.random.randrange(4) :]]
        cells = [self.random.choice(values[kind]) for _ in range(prod(shape))]
        written = [text(cell) for cell in cells]
        if shape and 0 not in shape and self.random.random() < 0.5:
            source = f"m!{nested(shape, written)}"
        else:
            source = f"flat_{kind}({nested([len(cells)], written)}, {shape})"
        return source, Model(kind, shape, cells)

    def expression(self, kind: str, depth: int) -> tuple[str, Model]:
        names = [name for name, model in self.live.items() if model.kind == kind]
        if names and (depth == 0 or self.random.random() < 0.2):
            name = self.random.choice(names)
            form = self.random.choice(["{}", "{}", "{}.copy()", "same({})"])
            return form.format(name), self.live[name]
        if depth == 0 or self.random.random() < 0.1:
            return self.matrix(kind, NUMBERS)
        sign = self.random.choice("+-*")
        source = kind
        if kind not in LIMITS and self.random.random() < 0.25:
            sign = "/"
            source = self.random.choice(["float64", *LIMITS]) if kind == "float64" else kind
        left_text, left = self.expression(source, depth - 1)
        right_text, right = self.expression(source, depth - 1)
        if sign != "/" and self.random.random() < 0.3:
            if self.random.random() < 0.5:
                right_text, right = self.number(source)
            else:
                left_text, left = self.number(source)
        elif sign == "/" and self.random.random() < 0.5:
            right = Model(source, [], [self.random.choice([-2, 1, 3, 4])])
            right.cells = [right.cells[0] if source in LIMITS else float(right.cells[0])]
            right_text = f"({text(right.cells[0])})"
        if left_text.startswith("m![") and (right_text.startswith("m![") or not right.shape and right_text[0] != "s"):
            left_text = f"same_{source}({left_text})"  # Neither operand would name the type.
        return f"({left_text} {sign} {right_text})", combine(sign, left, right)

    def step(self) -> None:
        action = self.random.choice(["bind", "bind", "alias", "compound", "compound", "show", "checked", "set", "one"])
        kind = self.random.choice(list(NUMBERS))
        names = [name for name, model in self.live.items() if model.kind == kind]
        if action == "checked":
            return self.checked(kind)
        if not names or action == "bind":
            source, model = self.expression(kind, self.random.randrange(4))
            name = f"v{len(self.live)}"
            self.emit(f"let {name}: Matrix[{kind}] = {source}")
            if source in self.live:
                model = self.live[source]
            elif model in self.live.values() and not source.startswith("same("):
                model = Model(kind, model.shape, list(model.cells))
            self.live[name] = model
            return None
        name = self.random.choice(names)
        model = self.live[name]
        if action == "alias":
            self.live[f"v{len(self.live)}"] = model
            self.emit(f"let v{len(self.live) - 1} = {name}")
        elif action == "compound":
            sign = self.random.choice("+-*")
            source, value = (
                self.expression(kind, self.random.randrange(3)) if self.random.random() < 0.7 else (self.number(kind))
            )
            self.live[name] = combine(sign, model, value)
            self.emit(f"{name} {sign}= {source}")
        elif action == "show":
            source, result = self.expression(kind, 3)
            self.show(f"same_{kind}({source})", result)
        elif action == "set" and model.cells:
            position = self.random.randrange(len(model.cells))
            index = list(product(*map(range, model.shape)))[position]
            model.cells[position] = self.random.choice(NUMBERS[kind])
            self.emit(f"{name}.set({list(index)}, {text(model.cells[position])})")
        else:
            limit = LIMITS.get(kind)
            if limit is not None and -limit in model.cells:
                return None
            self.show(f"{name}.negate()", Model(kind, model.shape, [-cell for cell in model.cells]))
            self.show(f"{name}.abs()", Model(kind, model.shape, [abs(cell) for cell in model.cells]))
        return None

    def checked(self, kind: str) -> None:
        """Use the functions that return a Result, with values that often have none."""
        values = {**NUMBERS, **EXTREMES} if self.random.random() < 0.6 else NUMBERS
        (left_text, left), (right_text, right) = (self.matrix(kind, values) for _ in range(2))
        sign = self.random.choice("+-*/")
        call = f"matrix.{CHECKED[sign]}(same_{kind}({left_text}), same_{kind}({right_text}))"
        try:
            result = combine(sign, left, right)
        except Problem as problem:
            self.emit(f"print(code({call}))")
            self.expected.append(str(problem))
            return
        self.emit(f"print({call})")
        self.expected.append(f"Ok({rows(result)})")

    def source(self) -> str:
        helpers = ["import std.numbers.matrix as matrix", "from std.numbers.matrix import MatrixError", ""]
        helpers += ["fn same[T](m: Matrix[T]) -> Matrix[T]:", "    return m", ""]
        helpers += ["fn code[T](result: Result[Matrix[T], MatrixError]) -> string:"]
        helpers += ["    return match result:", "        Ok(_) => 'ok'", "        Err(error) => `{error.reason}`", ""]
        for kind in NUMBERS:
            helpers += [f"fn same_{kind}(m: Matrix[{kind}]) -> Matrix[{kind}]:", "    return m", ""]
            helpers += [f"fn flat_{kind}(values: list[{kind}], shape: list[int64]) -> Matrix[{kind}]:"]
            helpers += [f"    return match matrix.from_flat[{kind}](values, shape):", "        Ok(m) => m"]
            helpers += [f"        Err(_) => matrix.zeros[{kind}]([0])", ""]
        return "\n".join([*helpers, "fn main() -> None:", *self.lines, ""])


@pytest.mark.parametrize("seed", range(8))
def test_random_arithmetic_matches_the_model(tmp_path: Path, seed: int) -> None:
    program = Program(seed)
    for _ in range(80):
        # An operator without a result would stop the program, so the step is left out.
        with suppress(Problem):
            program.step()
    for name, model in program.live.items():
        program.show(name, model)
    run_with_asan(tmp_path, program.source(), "\n".join([*program.expected, ""]))
