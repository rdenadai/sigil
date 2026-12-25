"""Random programs over matrices, compared with a plain Python model of shapes and flat lists.

Coverage program: docs/examples/02-intermediate/24-matrices.sl.
"""

from __future__ import annotations

import random
from itertools import product
from math import prod
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = E2E_SKIP

VALUES = {
    "int8": [-128, -1, 0, 7, 127],
    "int32": [-(1 << 31), -5, 0, 12, (1 << 31) - 1],
    "int64": [-(1 << 62), -5, 0, 12, (1 << 63) - 1],
    "float32": [-1.5, 0.0, 0.25, 3.0],
    "float64": [-1.5, 0.0, 0.1, 3.0],
    "bool": [True, False],
}


class Model:
    """One matrix: aliases are the same Python object."""

    def __init__(self, kind: str, shape: list[int], cells: list) -> None:
        self.kind, self.shape, self.cells = kind, shape, cells

    def offset(self, index: tuple[int, ...]) -> int:
        offset = 0
        for position, length in zip(index, self.shape, strict=True):
            offset = offset * length + position
        return offset


def text(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(int(value)) if isinstance(value, float) and value == int(value) else str(value)


def nested(shape: list[int], cells: list[str], separator: str = ", ", depth: int = 0) -> str:
    """Write cells as nested brackets; the text of a matrix also starts each row on its own line."""
    if not shape:
        return cells[0]
    step = prod(shape[1:])
    rows = [nested(shape[1:], cells[i * step : (i + 1) * step], separator, depth + 1) for i in range(shape[0])]
    between = ", " if len(shape) == 1 or separator == ", " else ",\n" + " " * (depth + 1)
    return "[" + between.join(rows) + "]"


class Program:
    def __init__(self, seed: int) -> None:
        self.random = random.Random(seed)
        self.lines: list[str] = []
        self.expected: list[str] = []
        self.live: dict[str, Model] = {}
        self.names = 0

    def emit(self, line: str) -> None:
        self.lines.append(f"    {line}")

    def show(self, expression: str, result: str) -> None:
        self.emit(f"print({expression})")
        self.expected.append(result)

    def bind(self, model: Model, expression: str) -> None:
        self.names += 1
        name = f"v{self.names}"
        self.emit(f"let {name}: Matrix[{model.kind}] = {expression}")
        self.live[name] = model

    def create(self) -> None:
        kind = self.random.choice(list(VALUES))
        shape = [self.random.choice([0, 1, 2, 2, 3, 3]) for _ in range(self.random.randrange(4))]
        cells = [self.random.choice(VALUES[kind]) for _ in range(prod(shape))]
        written = [text(cell) for cell in cells]
        flat = nested([len(cells)], written)
        forms = [f"try matrix.from_flat(typed_{kind}_1({flat}), {shape})"]
        if shape and 0 not in shape:
            rows = nested(shape, written)
            forms += [f"m!{rows}", f"try matrix.from_nested(typed_{kind}_{len(shape)}({rows}))"]
        self.bind(Model(kind, shape, cells), self.random.choice(forms))

    def step(self) -> None:
        action = self.random.choice(["create", "alias", "copy", "set", "set", "get", "text", "equal", "lists", "shape"])
        if not self.live or action == "create":
            return self.create()
        name = self.random.choice(list(self.live))
        model = self.live[name]
        size = len(model.cells)
        if action == "alias":
            self.bind(model, name)
        elif action == "copy":
            self.bind(Model(model.kind, model.shape, list(model.cells)), f"{name}.copy()")
        elif action in {"set", "get"} and size:
            index = self.random.choice(list(product(*map(range, model.shape))))
            where = f"at({list(index)})" if self.random.random() < 0.3 else str(list(index))
            if action == "get":
                self.show(f"{name}.get({where})", text(model.cells[model.offset(index)]))
            else:
                value = self.random.choice(VALUES[model.kind])
                model.cells[model.offset(index)] = value
                self.emit(f"{name}.set({where}, {text(value)})")
        elif action == "text":
            self.show(name, nested(model.shape, list(map(text, model.cells)), "\n"))
        elif action == "equal":
            other = self.random.choice([key for key, value in self.live.items() if value.kind == model.kind])
            value = self.live[other]
            self.show(f"{name} == {other}", text(value.shape == model.shape and value.cells == model.cells))
            self.show(f"{name} is {other}", text(value is model))
        elif action == "lists":
            cells = list(map(text, model.cells))
            self.show(f"try {name}.to_flat_list()", nested([size], cells))
            if len(model.shape) == 2:
                self.show(f"try {name}.to_rows()", nested(model.shape, cells))
        else:
            self.show(f"`{{{name}.shape()}} {{{name}.size()}}`", f"{model.shape} {size}")

    def source(self) -> str:
        helpers = ["import std.numbers.matrix as matrix", "from std.numbers.matrix import MatrixError", ""]
        helpers += ["fn at(index: list[int64]) -> list[int64]:", "    return index", ""]
        for kind in VALUES:
            for depth in (1, 2, 3):
                nest = "list[" * depth + kind + "]" * depth
                helpers += [f"fn typed_{kind}_{depth}(values: {nest}) -> {nest}:", "    return values", ""]
        body = ["fn run() -> Result[None, MatrixError]:", *self.lines, "    return Ok(None)", ""]
        return "\n".join([*helpers, *body, "fn main() -> None:", "    print(run())", ""])


@pytest.mark.parametrize("seed", range(8))
def test_random_program_matches_the_model(tmp_path: Path, seed: int) -> None:
    program = Program(seed)
    for _ in range(70):
        program.step()
    for name in program.live:
        program.show(name, nested(program.live[name].shape, list(map(text, program.live[name].cells)), "\n"))
    run_with_asan(tmp_path, program.source(), "\n".join([*program.expected, "Ok(None)", ""]))
