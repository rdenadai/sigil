"""An update of a persistent collection copies one path of its tree, not the tree.

Coverage program: docs/examples/02-intermediate/23-persistent-collections.sl.
"""

import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]


VECTOR = """
    let items: list[int64] = []
    for i in range(int64(100000)):
        items.append(i)
    let value = PersistentVector[int64](items)"""
MAP = """
    let items: map[int64, int64] = {}
    for i in range(int64(100000)):
        items.set(i, i)
    let value = PersistentMap[int64, int64](items)"""


@pytest.mark.parametrize(
    ("start", "update"),
    [
        (VECTOR, "value.set(i * 7919 % 100000, i)"),
        (VECTOR, "value.append(i)"),
        (VECTOR, "value.append(i).pop()"),
        (MAP, "value.set(i * 7919 % 100000, i)"),
        (MAP, "value.set(-1 - i, i)"),
        (MAP, "value.remove(i)"),
    ],
    ids=["vector-set", "vector-append", "vector-pop", "map-replace", "map-add", "map-remove"],
)
def test_updates_of_a_large_collection_share_its_tree(tmp_path: Path, start: str, update: str) -> None:
    check_updates(
        tmp_path,
        f"""fn main() -> None:{start}
    unsafe:
        let started = clock()
    for i in range(int64(20000)):
        value := {update}
    unsafe:
        print(clock() - started)
    print(value.len() >= 80000)
""",
    )


def test_a_new_state_in_a_record_shares_the_tree(tmp_path: Path) -> None:
    check_updates(
        tmp_path,
        f"""record State:
    values: PersistentVector[int64]
    count: int64 = 0

fn main() -> None:{VECTOR}
    unsafe:
        let started = clock()
    let state = State {{ values: value }}
    for i in range(int64(20000)):
        state := State {{ values: state.values.set(i, -i), count: state.count + 1 }}
    unsafe:
        print(clock() - started)
    let (last, _) = (state, 1)
    print(last.values.len() == 100000 and state.count == 20000)
""",
    )


def test_a_large_map_and_set_are_built_in_place(tmp_path: Path) -> None:
    elapsed = measured(
        tmp_path,
        """fn main() -> None:
    let items: map[int64, int64] = {}
    let members: set[int64] = {}
    for i in range(int64(100000)):
        items.set(i, i)
        members.add(i)
    unsafe:
        let started = clock()
    let built = PersistentMap[int64, int64](items)
    let unique = PersistentSet[int64](members)
    unsafe:
        print(clock() - started)
    print(built.len() == 100000 and unique.len() == 100000)
""",
    )
    # A copied path for each entry takes 5 s or more, and nodes that are filled in place 0.3 s.
    assert elapsed < 2.0, f"building a map and a set took {elapsed:.2f}s"


def check_updates(tmp_path: Path, source: str) -> None:
    elapsed = measured(tmp_path, source)
    # 20,000 copies of 100,000 elements take 40 s or more; path copies take less than one second.
    assert elapsed < 15.0, f"20,000 updates took {elapsed:.2f}s"
    print(f"20,000 updates: {elapsed:.2f}s")


def measured(tmp_path: Path, source: str) -> float:
    """Run a program that prints the processor time of the part to measure, and whether its result is right."""
    program = tmp_path / "program.sl"
    program.write_text(
        f"from std.data.collections import PersistentMap, PersistentSet, PersistentVector\n\nextern 'C' fn clock() -> int64\n\n{source}"
    )
    compilation = compile_program(program, tmp_path / "build")
    assert compilation.returncode == 0, compilation.stderr

    result = subprocess.run([str(tmp_path / "build/program")], capture_output=True, text=True, check=False, timeout=60)
    assert result.returncode == 0, result.stderr
    microseconds, correct = result.stdout.split()
    assert correct == "true"
    return int(microseconds) / 1e6


@pytest.mark.parametrize(
    ("start", "update"),
    [
        (VECTOR, "set(i * 7919 % 100000, i)"),
        (VECTOR, "append(i)"),
        (MAP, "set(i * 7919 % 100000, i)"),
        (MAP, "remove(i)"),
    ],
    ids=["vector-set", "vector-append", "map-set", "map-remove"],
)
def test_an_update_of_the_only_version_changes_it_in_place(tmp_path: Path, start: str, update: str) -> None:
    program = tmp_path / "program.sl"
    program.write_text(
        f"""from std.data.collections import PersistentMap, PersistentVector

extern 'C' fn clock() -> int64

fn main() -> None:{start}
    unsafe:
        let started = clock()
    for i in range(int64(50000)):
        let before = value
        value := before.{update}
    unsafe:
        let copied = clock() - started
        started := clock()
    for i in range(int64(50000), 100000):
        value := value.{update}
    unsafe:
        print(`{{copied}} {{clock() - started}} {{value.len()}}`)
"""
    )
    compilation = compile_program(program, tmp_path / "build", "--optimize")
    assert compilation.returncode == 0, compilation.stderr
    result = subprocess.run([str(tmp_path / "build/program")], capture_output=True, text=True, check=True, timeout=60)
    copied, changed, _ = map(int, result.stdout.split())
    # A copied path takes 4 to 11 times as long. Both loops run in one process, so a busy machine slows both.
    print(f"copied {copied} us, in place {changed} us")
    assert changed < copied * 0.6
