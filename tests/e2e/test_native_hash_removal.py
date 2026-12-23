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
