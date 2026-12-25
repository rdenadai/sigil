"""Keys that share the low bits of their hashes do not make a map or a set slow.

Coverage program: docs/examples/02-intermediate/23-persistent-collections.sl.
"""

import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program
from tests.performance.processor_time import cpu_seconds

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]


@pytest.mark.parametrize(
    ("key", "count"),
    [
        ("i", 80000),
        ("i * 4294967296", 40000),
        ("i * 4294967296 + i % 4", 40000),
        ("float64(i)", 40000),
        ("float64(i) / 8.0", 40000),
        ("(i, 0)", 40000),
    ],
)
def test_similar_keys_do_not_make_the_index_slow(tmp_path: Path, key: str, count: int) -> None:
    kind = "float64" if "float64" in key else "tuple[int64, int64]" if "(i," in key else "int64"
    program = tmp_path / "program.sl"
    # The persistent collections give their elements in the order of the hashes. Building them takes most of the
    # program and says nothing about the index, so the program measures only the rest.
    program.write_text(f"""from std.data.collections import PersistentMap, PersistentSet

extern 'C' fn clock() -> int64

fn main() -> None:
    unsafe:
        let started = clock()
    let items: map[{kind}, int64] = {{}}
    let values: set[{kind}] = {{}}
    for i in range(int64({count})):
        items.set({key}, i)
        values.add({key})
    unsafe:
        let filled = clock()
    let kept_items = PersistentMap(items)
    let kept_values = PersistentSet(values)
    unsafe:
        let kept = clock()
    print(kept_items.to_map().len())
    print(kept_values.to_set().len())
    unsafe:
        print(clock() - kept + filled - started)
""")
    compilation = compile_program(program, tmp_path / "build")
    assert compilation.returncode == 0, compilation.stderr

    result = subprocess.run([str(tmp_path / "build/program")], capture_output=True, text=True, check=False, timeout=120)
    assert result.returncode == 0, result.stderr
    *lengths, microseconds = map(int, result.stdout.split())
    assert lengths == [count, count]
    elapsed = microseconds / 1e6
    # Below 0.1 s. Long runs of full slots take several seconds, and 10 s or more for most of these keys.
    assert elapsed < 2.0, f"{count} keys took {elapsed:.2f}s"
    print(f"{key}: {elapsed:.2f}s")


def test_a_removal_does_not_build_the_index_again(tmp_path: Path) -> None:
    program = tmp_path / "program.sl"
    program.write_text("""
fn main() -> None:
    let items: map[int64, int64] = {}
    let values: set[int64] = {}
    for i in range(int64(40000)):
        items.set(i, i)
        values.add(i)
    for i in range(int64(40000)):
        items.remove(39999 - i)
        values.remove(39999 - i)
    print(items.len() + values.len())
""")
    compilation = compile_program(program, tmp_path / "build")
    assert compilation.returncode == 0, compilation.stderr

    started = cpu_seconds()
    result = subprocess.run([str(tmp_path / "build/program")], capture_output=True, text=True, check=False, timeout=60)
    elapsed = cpu_seconds() - started

    assert (result.returncode, result.stdout) == (0, "0\n"), result.stderr
    # 80,000 new indexes took 18 s.
    assert elapsed < 5.0, f"80,000 removals took {elapsed:.2f}s"
    print(f"removals: {elapsed:.2f}s")


@pytest.mark.parametrize(
    "removal",
    [
        "items.remove(i)\n        values.remove(i)",
        "items.remove(i * 7919 % count)\n        values.remove(i * 7919 % count)",
        # A queue: the first entry leaves, and a new one comes.
        "for value in values:\n            first := value\n            break\n"
        "        items.remove(first)\n        values.remove(first)\n"
        "        items.set(count + i, i)\n        values.add(count + i)",
    ],
    ids=["first", "scattered", "queue"],
)
def test_the_time_of_a_removal_does_not_grow_with_the_collection(tmp_path: Path, removal: str) -> None:
    small, large = _times(
        tmp_path,
        f"""fn removals(count: int64) -> int64:
    let items: map[int64, int64] = {{}}
    let values: set[int64] = {{}}
    for i in range(count):
        items.set(i, i)
        values.add(i)
    let first: int64 = 0
    unsafe:
        let started = clock()
    for i in range(count):
        {removal}
    unsafe:
        return clock() - started
""",
    )
    # Both remove 64,000 entries from a map and a set. When a removal moved the entries after it and numbered the
    # index again, the large collections took 16 times longer.
    assert large < small * 5, f"{small} us in small collections, {large} us in large ones"
    print(f"{small} us in small collections, {large} us in large ones")


def test_a_loop_that_removes_elements_takes_linear_time(tmp_path: Path) -> None:
    small, large = _times(
        tmp_path,
        """fn removals(count: int64) -> int64:
    let values: set[int64] = {}
    for i in range(count):
        values.add(i)
    unsafe:
        let started = clock()
    for value in values:
        values.remove(value)
    unsafe:
        return clock() - started
""",
    )
    # When each step closed the hole of the last one, the large set took 16 times longer.
    assert large < small * 5, f"{small} us in small sets, {large} us in a large one"
    print(f"{small} us in small sets, {large} us in a large one")


def test_a_collection_that_was_large_removes_as_fast_as_a_small_one(tmp_path: Path) -> None:
    small, large = _times(
        tmp_path,
        """fn removals(peak: int64) -> int64:
    let items: map[int64, int64] = {}
    let values: set[int64] = {}
    for i in range(peak):
        items.set(i, i)
        values.add(i)
    for i in range(peak - 4):
        items.remove(i)
        values.remove(i)
    unsafe:
        let started = clock()
    # A queue with four entries.
    for i in range(int64(4000)):
        items.set(peak + i, i)
        values.add(peak + i)
        items.remove(peak - 4 + i)
        values.remove(peak - 4 + i)
    unsafe:
        return (clock() - started) * peak // 4000
""",
    )
    # The result is the time of 16 times 4,000 steps in both. When every few removals read the whole index, which
    # stays large, the second one took about 16 times longer.
    assert large < small * 5, f"{small} us after a small peak, {large} us after a large one"
    print(f"{small} us after a small peak, {large} us after a large one")


def _times(tmp_path: Path, removals: str) -> tuple[int, int]:
    """The processor time in us of 16 calls of `removals(4000)`, and of one call of `removals(64000)`."""
    program = tmp_path / "program.sl"
    program.write_text(f"""extern 'C' fn clock() -> int64

{removals}
fn main() -> None:
    let small: int64 = 0
    for _ in range(16):
        small += removals(4000)
    print(small)
    print(removals(64000))
""")
    compilation = compile_program(program, tmp_path / "build")
    assert compilation.returncode == 0, compilation.stderr

    result = subprocess.run([str(tmp_path / "build/program")], capture_output=True, text=True, check=False, timeout=120)
    assert result.returncode == 0, result.stderr
    small, large = map(int, result.stdout.split())
    return small, large
