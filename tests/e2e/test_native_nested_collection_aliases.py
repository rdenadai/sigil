"""A list, set or map stored in another collection is the same object, not a frozen copy.

Coverage program: docs/examples/02-intermediate/08g-map-methods.sl (grouping by key).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_list_read_from_map_changes_the_stored_list(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let groups: map[string, list[int32]] = {'x': [1]}
    let current: list[int32] = groups.get('x', [])
    current.append(2)
    print(current)
    print(groups)
""",
        "[1, 2]\n{x: [1, 2]}\n",
    )


def test_list_stored_with_set_stays_the_callers_list(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let groups: map[string, list[int32]] = {}
    let inner: list[int32] = [1]
    groups.set('x', inner)
    inner.append(3)
    print(groups.get('x', []))
    groups.set('x', [7])
    print(inner)
    print(groups)
""",
        "[1, 3]\n[1, 3]\n{x: [7]}\n",
    )


def test_nested_lists_change_through_get_and_loop_variable(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let first: list[int32] = [1]
    let outer: list[list[int32]] = [first, [5]]
    outer.get(0).append(2)
    for inner in outer:
        inner.append(9)
    print(outer)
    print(first)
    let cells: array[list[int32], 2] = ![[1], [2]]
    cells.get(1).append(3)
    print(cells)
""",
        "[[1, 2, 9], [5, 9]]\n[1, 2, 9]\n[[1], [2, 3]]\n",
    )


def test_maps_and_sets_inside_maps_change_in_place(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let no_map: map[string, int32] = {}
    let tables: map[string, map[string, int32]] = {'a': {'x': 1}}
    tables.get('a', no_map).set('y', 2)
    print(tables)
    let no_set: set[int32] = {}
    let tags: map[string, set[int32]] = {'a': {1}}
    tags.get('a', no_set).add(2)
    print(tags)
    let words: map[int64, list[string]] = {}
    for word in ['ant', 'wasp', 'bee']:
        if not words.contains(len(word)):
            words.set(len(word), [])
        words.get(len(word), []).append(word)
    print(words)
""",
        "{a: {x: 1, y: 2}}\n{a: {1, 2}}\n{3: [ant, bee], 4: [wasp]}\n",
    )


def test_tuple_snapshot_does_not_freeze_the_source_lists(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let inner: list[int32] = [1]
    let outer: list[list[int32]] = [inner]
    let fixed: tuple[list[list[int32]], int32] = (outer, 0)
    let many: tuple[list[int32], ...] = (inner,)
    inner.append(2)
    outer.append([3])
    print(outer)
    let (snapshot, _) = fixed
    print(snapshot)
""",
        "[[1, 2], [3]]\n[[1]]\n",
    )


def test_list_reached_through_a_tuple_stays_frozen(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let outer: list[list[int32]] = [[1]]
    let fixed: tuple[list[list[int32]], int32] = (outer, 2)
    let (first, _) = fixed
    let inner: list[int32] = first.get(0)
    inner.append(2)
    print('unreachable')
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert result.stdout == ""
    assert result.stderr == "cannot change a frozen list\n  --> program.sl:6:5\n"


@pytest.mark.parametrize(
    ("statements", "expected"),
    [
        ("entry.value.append('b')", "{k: [a, b]}\n"),
        ("entry.value.pop()", "{k: []}\n"),
        ("entry.value.remove(0)", "{k: []}\n"),
        ("entry.value.insert(0, 'z')\nentry.value.len()", "{k: [z, a]}\n"),
    ],
)
def test_method_statement_on_entry_value_runs(tmp_path: Path, statements: str, expected: str) -> None:
    body = "\n".join(f"        {line}" for line in statements.splitlines())
    run_with_asan(
        tmp_path,
        f"""fn main() -> Result[None, PipelineError]:
    let groups: map[string, list[string]] = {{'k': ['a']}}
    for entry in iter(groups):
{body}
    print(groups)
    return Ok(None)
""",
        expected,
    )


def test_method_calls_on_member_receivers_run(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Box:
    items: list[string] = []

    fn grow(self) -> int32:
        self.items.append('g')
        return 1


fn main() -> Result[None, PipelineError]:
    let tables: map[string, map[string, int32]] = {'a': {'x': 1}}
    for entry in iter(tables):
        entry.value.set('y', 2)
        entry.value.remove('x')
        print(entry.value.len())
    print(tables)
    let box = Box()
    box.items.append('a')
    box.grow()
    box.items.pop()
    print(box.items)
    return Ok(None)
""",
        "1\n{a: {y: 2}}\n[a]\n",
    )
