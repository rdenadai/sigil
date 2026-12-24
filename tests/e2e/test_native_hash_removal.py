"""A map and a set find every entry after removals anywhere in their order.

Coverage program: docs/examples/02-intermediate/08g-map-methods.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

STEPS = 3000
SPREAD = 120


def model(seed: int) -> str:
    """What the program prints, from a Python dict that sees the same operations."""
    state, entries, lines = seed, {}, []
    for step in range(STEPS):
        state = (state * 1103515245 + 12345) % 2147483648
        key = state // 65536 % SPREAD
        # Phases of growth and of shrinking, so that the index is tried almost empty and almost full.
        if state // 8 % 10 < (7 if step // 300 % 2 == 0 else 2):
            entries[key] = step
        else:
            entries.pop(key, None)
        if step % 100 == 99:
            lines += [
                str(len(entries)),
                f"[{', '.join(map(str, entries))}]",
                f"[{', '.join(map(str, entries.values()))}]",
            ]
    return "\n".join([*lines, "true"]) + "\n"


@pytest.mark.parametrize(
    ("kind", "make"),
    [
        ("int64", "n"),
        ("int64", "n * 4294967296"),
        ("float64", "float64(n)"),
        ("string", "`key {n}`"),
        ("tuple[int64, string]", "(n % 3, `{n}`)"),
    ],
)
@pytest.mark.parametrize("seed", [1, 77])
def test_entries_are_found_after_removals(tmp_path: Path, kind: str, make: str, seed: int) -> None:
    source = f"""
fn key_of(n: int64) -> {kind}:
    return {make}

fn main() -> None:
    let state = int64({seed})
    let entries: map[{kind}, int64] = {{}}
    let numbers: map[{kind}, int64] = {{}}
    let members: set[{kind}] = {{}}
    let right = true
    for n in range(int64({SPREAD})):
        numbers.set(key_of(n), n)
    for step in range(int64({STEPS})):
        state := (state * 1103515245 + 12345) % 2147483648
        let key = key_of(state // 65536 % {SPREAD})
        let phase: int64 = step // 300 % 2 == 0 ? 7 : 2
        if state // 8 % 10 < phase:
            entries.set(key, step)
            members.add(key)
        else:
            entries.remove(key)
            members.remove(key)
        for n in range(int64({SPREAD})):
            let each = key_of(n)
            if entries.contains(each) != members.contains(each):
                right := false
        if step % 100 == 99:
            print(entries.len())
            let order: list[int64] = []
            for each in entries.keys():
                order.append(numbers.get(each, -1))
            print(order)
            print(entries.values())
            for each in entries.keys():
                if entries.get(each, -1) < 0 or not members.contains(each):
                    right := false
    print(right and members.len() == entries.len())
"""
    run_with_asan(tmp_path, source, model(seed))


# A removal leaves a hole in the entries. Nothing that a program reads shows the holes.
def test_random_changes_keep_the_order_of_insertion(tmp_path: Path) -> None:
    source = """fn step(state: int64) -> int64:
    return (state * 1103515245 + 12345) % 2147483648

fn check(items: map[string, int64], values: set[string], keys: list[string], kept: list[int64]) -> Result[None, PipelineError]:
    assert items.keys() == keys
    assert items.values() == kept
    let position: int64 = 0
    for value in values:
        assert value == keys.get(position)
        position += 1
    assert position == keys.len()
    position := 0
    for entry in iter(items):
        assert entry.key == keys.get(position)
        assert entry.value == kept.get(position)
        position += 1
    assert position == keys.len()
    return Ok(None)

fn position_of(keys: list[string], key: string) -> int64:
    for i in range(keys.len()):
        if keys.get(i) == key:
            return i
    return -1

fn run(seed: int64, spread: int64, removals: int64, reads: int64) -> Result[None, PipelineError]:
    let items: map[string, int64] = {}
    let values: set[string] = {}
    let keys: list[string] = []
    let kept: list[int64] = []
    let state = seed
    for turn in range(int64(1500)):
        state := step(state)
        let key = `key {state // 65536 % spread}`
        let position = position_of(keys, key)
        state := step(state)
        if state // 65536 % 10 < removals:
            assert items.contains(key) == (position >= 0)
            items.remove(key)
            values.remove(key)
            if position >= 0:
                keys.remove(position)
                kept.remove(position)
        else:
            items.set(key, turn)
            values.add(key)
            if position >= 0:
                kept.set(position, turn)
            else:
                keys.append(key)
                kept.append(turn)
        assert items.len() == keys.len()
        assert values.len() == keys.len()
        if turn % reads == 0:
            try check(items, values, keys, kept)
    try check(items, values, keys, kept)
    for key in keys.clone():
        assert items.get(key, -1) == kept.get(position_of(keys, key))
        items.remove(key)
        values.remove(key)
    print(`{items} {values}`)
    return Ok(None)

fn main() -> Result[None, PipelineError]:
    try run(1, 40, 5, 7)
    try run(2, 300, 4, 97)
    try run(3, 1000, 5, 400)
    try run(4, 12, 6, 1)
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "{} {}\n" * 4)


def test_copies_and_equality_after_removals(tmp_path: Path) -> None:
    source = """record Held:
    items: map[string, list[int64]]
    values: set[string]

fn main() -> None:
    let items: map[string, list[int64]] = {}
    let values: set[string] = {}
    for i in range(int64(10)):
        items.set(`k{i}`, [i])
        values.add(`k{i}`)
    for i in [int64(0), 1, 4, 7, 9]:
        items.remove(`k{i}`)
        values.remove(`k{i}`)
    let same_items: map[string, list[int64]] = {'k8': [8], 'k6': [6], 'k5': [5], 'k3': [3], 'k2': [2]}
    let same_values = {'k8', 'k6', 'k5', 'k3', 'k2'}
    print(items == same_items)
    print(values == same_values)
    let held = Held { items: items, values: values }
    print(held == Held { items: same_items, values: same_values })
    let copy = items.clone()
    items.remove('k3')
    values.remove('k3')
    items.set('k3', [int64(33)])
    values.add('k3')
    print(copy)
    print(held)
    print(items)
    print(values)
    print('k3' in values and not ('k4' in items))
    print(any(values, {'k9'}).contains('k5'))
    items.remove('k5')
    items.clear()
    items.set('new', [])
    print(`{items} {items.len()}`)
"""
    run_with_asan(
        tmp_path,
        source,
        "true\ntrue\ntrue\n"
        "{k2: [2], k3: [3], k5: [5], k6: [6], k8: [8]}\n"
        "Held { items: {k2: [2], k3: [3], k5: [5], k6: [6], k8: [8]}, values: {k2, k3, k5, k6, k8} }\n"
        "{k2: [2], k5: [5], k6: [6], k8: [8], k3: [33]}\n"
        "{k2, k5, k6, k8, k3}\ntrue\nany(true, false)\n{new: []} 1\n",
    )


def test_a_key_that_reads_its_own_collection_finds_every_entry(tmp_path: Path) -> None:
    source = """let shared: map[tuple[Key, Key], int64] = {}
let reads: int64 = 0

class Key:
    pub number: int64

    fn new(number: int64):
        self.number = number

    pub fn equals(self, other: Key) -> bool:
        # The reads close the holes while a search compares its keys.
        reads += shared.keys().len()
        return self.number == other.number

    pub fn hash(self) -> int64:
        reads += shared.len()
        return self.number % 3

fn key(number: int64) -> tuple[Key, Key]:
    return (Key(number), Key(number + 1))

fn main() -> None:
    for i in range(int64(24)):
        shared.set(key(i), i)
    for i in [int64(3), 4, 11, 0, 17, 20, 5, 12]:
        print(shared.remove(key(i)) ?? -1)
    shared.set(key(4), 40)
    print(shared.values())
    let found: int64 = 0
    for i in range(int64(24)):
        if shared.contains(key(i)):
            found += 1
    print(found)
    print(reads > 0)
    shared.clear()
"""
    run_with_asan(
        tmp_path,
        source,
        "3\n4\n11\n0\n17\n20\n5\n12\n[1, 2, 6, 7, 8, 9, 10, 13, 14, 15, 16, 18, 19, 21, 22, 23, 40]\n17\ntrue\n",
    )


def test_a_large_key_that_reads_its_own_collection_stays_whole(tmp_path: Path) -> None:
    """The key takes 80 bytes, more than the runtime keeps on the stack while `equals` runs."""
    source = """let shared: map[PLACE, string] = {}
let members: set[PLACE] = {}
let reads: int64 = 0

class Name:
    pub text: string

    fn new(text: string):
        self.text = text

    pub fn equals(self, other: Name) -> bool:
        reads += shared.keys().len()
        for _ in members:
            reads += 1
        return self.text == other.text

    pub fn hash(self) -> int64:
        return self.text.len()

fn place(n: int64) -> PLACE:
    return (1, 2, 3, 4, 5, 6, 7, 8, Name(`name {n + 10}`), `note {n}`)

fn main() -> None:
    for n in range(int64(16)):
        shared.set(place(n), `value {n}`)
        members.add(place(n))
    for n in [int64(3), 0, 7, 12, 9]:
        print(`{shared.remove(place(n)) ?? 'none'} {members.remove(place(n))}`)
    shared.set(place(7), `again {7}`)
    members.add(place(7))
    let found: int64 = 0
    for n in range(int64(16)):
        if shared.contains(place(n)) and members.contains(place(n)):
            found += 1
    print(found)
    print(shared.values())
    for member in members:
        if shared.contains(member):
            found += 1
    print(found)
    print(reads > 0)
    shared.clear()
    members.clear()
"""
    place = f"tuple[{'int64, ' * 8}Name, string]"
    kept = [1, 2, 4, 5, 6, 8, 10, 11, 13, 14, 15]
    run_with_asan(
        tmp_path,
        source.replace("PLACE", place),
        "".join(f"value {n} true\n" for n in (3, 0, 7, 12, 9))
        + f"12\n[{', '.join(f'value {n}' for n in kept)}, again 7]\n24\ntrue\n",
    )


def test_a_removal_during_an_iteration_does_what_it_did(tmp_path: Path) -> None:
    source = """fn read(items: map[int64, int64]) -> Result[int64, PipelineError]:
    let total: int64 = 0
    for entry in iter(items):
        total += entry.value
        items.remove(3)
    return Ok(total)

fn main() -> None:
    # A set gives its elements by their position, so the one after a removed element comes too early.
    let values = {1, 2, 3, 4, 5}
    values.remove(2)
    for value in values:
        print(value)
        values.remove(3)
    let items: map[int64, int64] = {1: 1, 2: 2, 3: 3, 4: 4}
    items.remove(2)
    match read(items):
        Ok(total) => print(total)
        Err(_) => print('changed')
"""
    run_with_asan(tmp_path, source, "1\n4\n5\nchanged\n")
