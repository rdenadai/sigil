"""A single lookup for the word counter in tests/benchmarks/programs/word_count.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("optimize", [False, True])
def test_map_increment_handles_equal_keys_growth_and_reinsertion(tmp_path: Path, optimize: bool) -> None:
    source = """fn main() -> None:
    let counts: map[string, int64] = {}
    for i in 0..512:
        let key = `key-{i % 128}`
        counts.set(key, counts.get(key, 0) + 1)
    let alias = counts
    let first = 'key-0'
    alias.remove(first)
    counts.set(first, counts.get(first, 0) + 1)
    let position = 0
    for k, v in alias:
        position += 1
        assert k == `key-{position % 128}`
        assert v == (position == 128 ? 1 : 4)
    print(position)
"""
    run_with_asan(tmp_path, source, "128\n", optimize=optimize)
    ir = (tmp_path / "build/program.ll").read_text()
    assert "sigil_map_increment_i64" in ir
    assert "sigil_map_get" not in ir
    assert "sigil_map_set" not in ir


@pytest.mark.parametrize("optimize", [False, True])
def test_map_increment_overflow_points_at_addition(tmp_path: Path, optimize: bool) -> None:
    source = """fn main() -> None:
    let k = 'a'
    let m: map[string, int64] = {}
    m.set(k, 9223372036854775807)
    m.set(k,
        m.get(k, 0) + 1)
"""
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert result.returncode != 0
    assert "integer overflow" in result.stderr
    assert "program.sl:6:21" in result.stderr
    assert "sigil_map_increment_i64" in (tmp_path / "build/program.ll").read_text()


def test_map_increment_does_not_fuse_different_bindings_or_effectful_arguments(tmp_path: Path) -> None:
    source = """class Key:
    value: int32

    fn new(value: int32):
        self.value = value

fn mutate(m: map[string, int64]) -> int64:
    m.clear()
    return 1

fn key() -> string:
    print('key')
    return 'x'

fn main() -> None:
    let k = 'x'
    let y = 'y'
    let counts: map[string, int64] = {}
    let other: map[string, int64] = {}
    counts.set(k, counts.get(k, 7) + 1)
    counts.set(y, counts.get(k, 0) + 1)
    other.set(y, counts.get(y, 0) + 1)
    print(other.get(y, 0))
    counts.set(k, counts.get(k, 0) + mutate(counts))
    print(counts.get(k, 0))
    counts.set(key(), counts.get(key(), 0) + 1)
    print(counts.get(k, 0))
    let obj = Key(3)
    let objects: map[Key, int64] = {}
    objects.set(obj, objects.get(obj, 0) + 1)
    print(objects.get(obj, 0))
    let small: map[string, int32] = {}
    small.set(k, small.get(k, 0) + 1)
    print(small.get(k, 0))
"""
    run_with_asan(tmp_path, source, "10\n9\nkey\nkey\n10\n1\n1\n", optimize=True)
    ir = (tmp_path / "build/program.ll").read_text()
    assert "sigil_map_increment_i64" not in ir
    assert "sigil_map_get" in ir and "sigil_map_set" in ir
