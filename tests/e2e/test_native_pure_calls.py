"""Purity following recursive calls and operations invoked by the standard library."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import NATIVE_ONLY, E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("local", [False, True])
def test_recursive_writes_reach_only_the_mutated_arguments(tmp_path: Path, local: bool) -> None:
    destination = "out" if local else "values"
    source = f"""fn fill(values: list[int32], n: int32) -> None:
    if n > 0:
        values.append(n)
        fill(values, n - 1)
pure fn sizes(values: list[int32]) -> int64:
    let out: list[int32] = []
    fill({destination}, 3)
    return out.len()
fn main() -> None:
    print(sizes([]))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if local:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "3\n"
    else:
        assert result.returncode != 0
        assert "E0391" in result.stderr
        assert "changes its parameter 'values'" in result.stderr


def test_lookup_in_persistent_map_calls_the_hash_implementation(tmp_path: Path) -> None:
    source = """from std.data.collections import PersistentMap
let seen: list[int32] = []
class Key:
    pub n: int32 = 1
    pub fn equals(self, other: Self) -> bool:
        return self.n == other.n
    pub fn hash(self) -> int64:
        seen.append(1)
        return 1
pure fn has(items: PersistentMap[Key, int32], key: Key) -> bool:
    return items.contains(key)
fn main() -> None:
    print(1)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0390" in result.stderr
    assert "changes the module variable 'seen'" in result.stderr


@NATIVE_ONLY
@pytest.mark.parametrize("check", ["assert first == second", "assert maybe matches None"])
def test_failed_assertion_would_run_the_text_method(tmp_path: Path, check: str) -> None:
    source = f"""let seen: list[int32] = []
class Item:
    pub n: int32 = 1
    pub fn to_string(self) -> string:
        seen.append(1)
        return 'item'
pure fn check(first: Item, second: Item, maybe: Option[Item]) -> None:
    {check}
fn main() -> None:
    print(1)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0390" in result.stderr
    assert "changes the module variable 'seen'" in result.stderr


def test_recursive_slices_are_fresh_even_if_a_base_case_returns_its_input(tmp_path: Path) -> None:
    source = """pure fn trim(values: list[int32]) -> list[int32]:
    if values.len() < 2:
        return values
    let rest: list[int32] = []
    for value in values:
        if value > 0:
            rest.append(value - 1)
    return trim(rest)
fn main() -> None:
    print(trim([1, 2]).len())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


def test_persistent_append_builds_an_independent_tail(tmp_path: Path) -> None:
    source = """from std.data.collections import PersistentVector
let seen: list[int32] = []
class Item:
    pub n: int32 = 1
    pub fn equals(self, other: Self) -> bool:
        seen.append(1)
        return self.n == other.n
pure fn size(items: PersistentVector[Item], item: Item) -> int64:
    return items.append(item).len()
fn main() -> None:
    let items = PersistentVector[Item]([Item()])
    print(size(items, Item()))
    print(items.len())
    print(seen.len())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n1\n0\n"
