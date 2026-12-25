"""Random programs that keep persistent collections in records and tuples, checked against a Python model.

Coverage program: docs/examples/02-intermediate/23-persistent-collections.sl. Run it with more seeds by hand:
`SIGIL_PERSISTENT_SEEDS=200 pytest tests/e2e/test_native_random_persistent.py`.
"""

from __future__ import annotations

import os
import random
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]
SEEDS = int(os.environ.get("SIGIL_PERSISTENT_SEEDS", "4"))

HEADER = """from std.data.collections import PersistentMap, PersistentSet, PersistentVector

class Cell:
    pub n: int32

    fn new(n: int32):
        self.n = n

record State:
    numbers: PersistentVector[int32]
    rows: PersistentMap[string, PersistentVector[int32]]
    lists: PersistentVector[list[int32]]

record Box[T]:
    held: Option[T]
    seen: PersistentSet[int32]

fn same[T](value: T) -> T:
    return value

fn cells(items: PersistentVector[Cell]) -> list[int32]:
    let found: list[int32] = []
    for item in items.to_list():
        found.append(item.n)
    return found

fn show(state: State) -> None:
    print(`{state.numbers.to_list()} {state.rows.len()} {state.lists.to_list()}`)
    for key in ['a', 'b', 'c', 'd']:
        print(state.rows.get(key, PersistentVector([])).to_list())

fn main() -> None:
"""


@dataclass(frozen=True)
class State:
    numbers: tuple[int, ...]
    rows: dict[str, tuple[int, ...]]
    lists: tuple[list[int], ...]

    def key(self) -> tuple[object, ...]:
        return self.numbers, tuple(sorted(self.rows.items())), tuple(map(tuple, self.lists))


class Program:
    """Emit statements and compute what they print. A frozen copy is a new Python list that nothing changes."""

    def __init__(self, seed: int) -> None:
        self.random = random.Random(seed)
        self.lines: list[str] = []
        self.output: list[str] = []
        self.count = 0
        self.vectors: dict[str, tuple[int, ...]] = {}
        self.maps: dict[str, dict[str, tuple[int, ...]]] = {}
        self.live: dict[str, list[int]] = {}
        self.lists: dict[str, tuple[list[int], ...]] = {}
        self.states: dict[str, State] = {}
        # A cell is a list of one number, so that two names can share it.
        self.cells: dict[str, list[int]] = {}
        self.groups: dict[str, tuple[list[int], ...]] = {}

    def name(self, prefix: str) -> str:
        self.count += 1
        return f"{prefix}{self.count}"

    def let(self, prefix: str, value: str) -> str:
        name = self.name(prefix)
        self.lines.append(f"let {name} = {value}")
        return name

    def show(self, expression: str, expected: object) -> None:
        self.lines.append(f"print({expression})")
        self.output.append(str(expected).lower() if isinstance(expected, bool) else str(expected))

    def pick(self, names: dict[str, object]) -> str:
        return self.random.choice(list(names))

    def start(self) -> None:
        long = tuple(range(self.random.choice([0, 1, 31, 33, 70])))
        self.vectors[self.let("v", f"PersistentVector[int32]({list(long)})")] = long
        self.maps[self.let("m", "PersistentMap[string, PersistentVector[int32]]({})")] = {}
        self.live[self.let("l", "[1]")] = [1]
        self.lists[self.let("p", "PersistentVector[list[int32]]([])")] = ()
        self.cells[self.let("c", "Cell(1)")] = [1]
        self.groups[self.let("g", "PersistentVector[Cell]([])")] = ()
        self.make_state()

    def update_vector(self) -> None:
        name = self.pick(self.vectors)
        items = self.vectors[name]
        choice = self.random.randrange(3)
        if choice == 0 or not items:
            value = self.random.randrange(3)
            self.vectors[self.let("v", f"{name}.append({value})")] = (*items, value)
        elif choice == 1:
            index = self.random.randrange(len(items))
            self.vectors[self.let("v", f"{name}.set({index}, 7)")] = (*items[:index], 7, *items[index + 1 :])
        else:
            self.vectors[self.let("v", f"{name}.pop()")] = items[:-1]

    def update_map(self) -> None:
        name, key = self.pick(self.maps), self.random.choice("abcd")
        rows = dict(self.maps[name])
        if self.random.random() < 0.3:
            rows.pop(key, None)
            self.maps[self.let("m", f"{name}.remove('{key}')")] = rows
        else:
            vector = self.pick(self.vectors)
            rows[key] = self.vectors[vector]
            self.maps[self.let("m", f"{name}.set('{key}', {vector})")] = rows

    def update_lists(self) -> None:
        name, item = self.pick(self.lists), self.pick(self.live)
        made = self.let("p", f"{name}.append({item})")
        self.lists[made] = (*self.lists[name], self.live[item])

    def change_live(self) -> None:
        name = self.pick(self.live)
        self.live[name].append(5)
        self.lines.append(f"{name}.append(5)")
        cell = self.pick(self.cells)
        self.cells[cell][0] += 1
        self.lines.append(f"{cell}.n := {cell}.n + 1")

    def make_state(self) -> None:
        numbers, rows, lists = self.pick(self.vectors), self.pick(self.maps), self.pick(self.lists)
        name = self.let("s", f"State {{ numbers: {numbers}, rows: {rows}, lists: {lists} }}")
        self.states[name] = State(self.vectors[numbers], self.maps[rows], tuple(map(list, self.lists[lists])))

    def change_state(self) -> None:
        name, numbers = self.pick(self.states), self.pick(self.vectors)
        old = self.states[name]
        if self.random.random() < 0.5:
            made = self.let("s", f"State {{ ...{name}, numbers: {numbers} }}")
            self.states[made] = replace(old, numbers=self.vectors[numbers])
        else:
            item = self.pick(self.live)
            made = self.let("s", f"State {{ ...{name}, lists: {name}.lists.append({item}) }}")
            self.states[made] = replace(old, lists=(*old.lists, list(self.live[item])))

    def read_state(self) -> None:
        name = self.pick(self.states)
        state = self.states[name]
        self.vectors[self.let("v", f"{name}.numbers")] = state.numbers
        self.maps[self.let("m", f"same({name}).rows")] = state.rows
        self.lists[self.let("p", f"{name}.lists")] = state.lists
        self.lines.append(f"show({name})")
        self.output.append(f"{list(state.numbers)} {len(state.rows)} {list(map(list, state.lists))}")
        self.output.extend(str(list(state.rows.get(key, ()))) for key in "abcd")

    def compare(self) -> None:
        left, right = self.pick(self.states), self.pick(self.states)
        equal = self.states[left].key() == self.states[right].key()
        self.show(f"{left} == {right}", equal)
        self.show(f"({left}, 1) == ({right}, 1)", equal)
        first, second = self.pick(self.vectors), self.pick(self.vectors)
        same = self.vectors[first] == self.vectors[second]
        self.show(f"{first} == {second}", same)
        self.show(f"{{{first}: 1}}.get({second}, 0)", int(same))
        self.show(f"{{({first}, 'x'), ({second}, 'x')}}.len()", 1 if same else 2)
        one, two = self.pick(self.maps), self.pick(self.maps)
        self.show(f"{one} == {two}", self.maps[one] == self.maps[two])
        self.show(f"{{{one}, {two}}}.len()", 1 if self.maps[one] == self.maps[two] else 2)

    def use_box(self) -> None:
        name = self.pick(self.vectors)
        items = self.vectors[name]
        box = self.let("b", f"Box {{ held: {name}, seen: PersistentSet({{1, 2}}) }}")
        empty = f"Box[PersistentVector[int32]] {{ ...{box}, held: None }}"
        self.show(f"{{{box}: 1, {empty}: 2}}.get(same({box}), 0)", 1)
        self.vectors[self.let("v", f"{box}.held ?? PersistentVector([])")] = items

    def group(self) -> None:
        name, cell = self.pick(self.groups), self.pick(self.cells)
        made = self.let("g", f"{name}.append({cell})")
        self.groups[made] = (*self.groups[name], self.cells[cell])

    def hold_group(self) -> None:
        name = self.pick(self.groups)
        pair = self.let("t", f"({name}, {self.random.randrange(9)})")
        held = self.name("g")
        self.lines.append(f"let ({held}, _) = {pair}")
        self.groups[held] = tuple(map(list, self.groups[name]))

    def read_groups(self) -> None:
        for name, group in self.groups.items():
            self.show(f"cells({name})", [cell[0] for cell in group])
        for name, lists in self.lists.items():
            self.show(f"{name}.to_list()", list(map(list, lists)))

    def source(self) -> str:
        self.start()
        steps = [
            self.update_vector,
            self.update_map,
            self.update_lists,
            self.change_live,
            self.make_state,
            self.change_state,
            self.read_state,
            self.compare,
            self.use_box,
            self.group,
            self.hold_group,
        ]
        for _ in range(45):
            self.random.choice(steps)()
        self.read_groups()
        return HEADER + "".join(f"    {line}\n" for line in self.lines)


@pytest.mark.parametrize("seed", range(SEEDS))
def test_a_random_program_gives_what_the_model_says(tmp_path: Path, seed: int) -> None:
    program = Program(seed)
    source = program.source()
    run_with_asan(tmp_path, source, "".join(f"{line}\n" for line in program.output))
