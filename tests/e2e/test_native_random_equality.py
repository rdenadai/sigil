"""Random classes with `equals` and `hash`, as in 03-advanced/16f-equality-and-hashing.sl, against a Python model."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = E2E_SKIP


@dataclass
class Shape:
    """A class of the program. `root` is the class that introduces `equals`, and `modulus` what it compares."""

    name: str
    base: Shape | None
    root: Shape | None = None
    modulus: int = 0
    lines: list[str] = field(default_factory=list)

    def extends(self, other: Shape) -> bool:
        return self is other or self.base is not None and self.base.extends(other)


@dataclass(eq=False)
class Item:
    shape: Shape
    value: int

    def equals(self, other: Item) -> bool:
        if self.shape.root is None or other.shape.root is None or self.shape.root is not other.shape.root:
            return self is other
        return self.value % self.shape.root.modulus == other.value % self.shape.root.modulus


def _shapes(rng: random.Random) -> list[Shape]:
    first = Shape(
        "C0", None, lines=["class C0:", "    pub v: int32", "    pub fn new(v: int32):", "        self.v = v"]
    )
    shapes = [first]
    for index in range(1, 7):
        base = rng.choice(shapes)
        shape = Shape(f"C{index}", base, base.root)
        shape.lines = [f"class {shape.name}({base.name}):", f"    pub f{index}: string = `f{{{index}}}`"]
        if shape.root is None and rng.random() < 0.6:
            shape.root, shape.modulus = shape, rng.randint(1, 4)
            other = "Self"
        elif shape.root is not None and rng.random() < 0.4:
            other = shape.root.name
        else:
            shapes.append(shape)
            continue
        override = "" if other == "Self" else "override "
        modulus = shape.root.modulus
        shape.lines += [
            f"    pub {override}fn equals(self, other: {other}) -> bool:",
            f"        return self.v % {modulus} == other.v % {modulus}",
            f"    pub {override}fn hash(self) -> int64:",
            f"        return int64(self.v % {modulus})",
        ]
        shapes.append(shape)
    return shapes


def _program(seed: int) -> tuple[str, str]:
    rng = random.Random(seed)
    shapes = _shapes(rng)
    items = [Item(rng.choice(shapes), rng.randint(0, 5)) for _ in range(9)]
    top = shapes[0]
    lines = [line for shape in shapes for line in shape.lines]
    lines += ["protocol Valued:", "    v: int32"]
    lines += ["fn same[T](a: T, b: T) -> bool:", "    return a == b", "fn main() -> None:"]
    lines += [f"    let x{index} = {item.shape.name}({item.value})" for index, item in enumerate(items)]
    expected: list[str] = []

    def emit(text: str, value: object) -> None:
        lines.append(f"    print({text})")
        expected.append(str(value).lower())

    def typed(prefix: str, kind: str) -> None:
        lines.extend(f"    let {prefix}{index}: {kind} = x{index}" for index in range(len(items)))

    def unique(members: list[Item]) -> list[Item]:
        found: list[Item] = []
        for member in members:
            if not any(member.equals(other) for other in found):
                found.append(member)
        return found

    typed("b", top.name)
    typed("p", "Valued")
    typed("o", f"Option[{top.name}]")
    for _ in range(14):
        left, right = rng.randrange(len(items)), rng.randrange(len(items))
        equal = items[left].equals(items[right])
        prefix = rng.choice("bpo")
        emit(f"{prefix}{left} == {prefix}{right}", equal)
        emit(f"same((b{left}, {left}), (b{right}, {left}))", equal)
    # Pairs of one static type below the top, whose own `equals` or identity decides.
    for shape in shapes[1:]:
        members = [index for index, item in enumerate(items) if item.shape.extends(shape)]
        for number, index in enumerate(members[:3]):
            lines.append(f"    let s{shape.name}{number}: {shape.name} = x{index}")
        for number, index in enumerate(members[1:3], start=1):
            emit(f"s{shape.name}0 == s{shape.name}{number}", items[members[0]].equals(items[index]))
    for prefix, kind in (("b", top.name), ("p", "Valued")):
        chosen = [rng.randrange(len(items)) for _ in range(6)]
        name = f"set_{prefix}"
        lines.append(f"    let {name}: set[{kind}] = {{{', '.join(f'{prefix}{index}' for index in chosen)}}}")
        members = unique([items[index] for index in chosen])
        emit(f"{name}.len()", len(members))
        for _ in range(6):
            index = rng.randrange(len(items))
            known = next((member for member in members if items[index].equals(member)), None)
            operation = rng.choice(("contains", "add", "remove"))
            emit(f"{name}.{operation}({prefix}{index})", (known is None) == (operation == "add"))
            if operation == "remove" and known is not None:
                members.remove(known)
            elif operation == "add" and known is None:
                members.append(items[index])
        emit(f"{name}.len()", len(members))
    lines.append(f"    let table: map[{top.name}, int32] = {{}}")
    table: list[tuple[Item, int]] = []
    for number in range(12):
        index = rng.randrange(len(items))
        known = next((entry for entry in table if items[index].equals(entry[0])), None)
        if rng.random() < 0.6:
            lines.append(f"    table.set(b{index}, {number})")
            if known is None:
                table.append((items[index], number))
            else:
                table[table.index(known)] = known[0], number
        else:
            emit(f"table.get(b{index}, -1)", -1 if known is None else known[1])
    emit("table.len()", len(table))
    listed = [rng.randrange(len(items)) for _ in range(4)]
    needle = rng.randrange(len(items))
    lines.append(f"    let row: list[{top.name}] = [{', '.join(f'b{index}' for index in listed)}]")
    emit(f"row.contains(b{needle})", any(items[index].equals(items[needle]) for index in listed))
    emit(f"b{needle} in row", any(items[index].equals(items[needle]) for index in listed))
    return "\n".join(lines) + "\n", "\n".join(expected) + "\n"


@pytest.mark.parametrize("seed", range(4))
def test_random_classes_compare_as_the_model(tmp_path: Path, seed: int) -> None:
    source, expected = _program(seed)
    run_with_asan(tmp_path, source, expected)
