from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_executes_map_get_and_set(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: map[int32, int32] = {1: 10}
    values.set(1, 42)
    return values.get(1, 0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_list_mutation_and_access(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: list[int32] = [7]
    values.append(35)
    return values.get(0) + values.get(1)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_nested_list_access(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: list[list[int32]] = [[7], [35]]
    let inner: list[int32] = values.get(1)
    return inner.get(0)
""",
    )

    assert result.returncode == 35, result.stderr


def test_native_nested_for_reuses_slots_across_continue_and_break(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let rows: list[list[int32]] = [[4], [5], [6]]
    let total = 0
    for round in 0..1000:
        for index, row in rows:
            let value = row.get(0)
            let adjusted: list[int32] = [value + round]
            if index == 0:
                continue
            total += adjusted.get(0) - round
            if index == 2:
                break
    print(total)
""",
        "11000\n",
    )


def test_native_compiler_executes_float32_list_operations(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: list[float32] = [7.0]
    values.append(35.0)
    if values.get(1) == 35.0:
        return 42
    return 1
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_copies_array_elements_in_generic_list(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: list[array[int32, 2]] = [![7, 35]]
    let item: array[int32, 2] = values.get(0)
    return item.get(1)
""",
    )

    assert result.returncode == 35, result.stderr


def test_native_compiler_deduplicates_option_values_in_set(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: set[Option[string]] = {'present', 'present'}
    if len(values) == 1:
        return 42
    return 1
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_manages_class_elements_in_generic_list(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32

    fn new(value: int32):
        self.value = value

fn main() -> int32:
    let counter: Counter = Counter(42)
    let values: list[Counter] = [counter]
    let copy: Counter = values.get(0)
    return copy.value
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_traps_invalid_list_get(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: list[int32] = [42]
    return values.get(1)
""",
    )

    assert result.returncode != 0


def test_native_compiler_executes_string_map_growth_and_fallback(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: map[string, int32] = {'first': 1}
    values.set('second', 35)
    return values.get('second', 0) + values.get('missing', 7)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_retains_aliased_list(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let first: list[int32] = [42]
    let second: list[int32] = first
    return second.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_retains_aliased_i32_set(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: set[int32] = {42}
    let alias: set[int32] = values
    return int32(values.len() + alias.len())
""",
    )

    assert result.returncode == 2, result.stderr


def test_native_compiler_links_all_set_retain_variants(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn use_f64(values: set[float64]) -> int32:
    return 42

fn use_bool(values: set[bool]) -> int32:
    return 42

fn main() -> int32:
    let f64_values: set[float64] = {42.0}
    let bool_values: set[bool] = {true}
    return use_f64(f64_values) + use_bool(bool_values) - 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_iterates_set(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: set[int32] = {7, 35}
    let total: int32 = 0
    for value in values:
        total += value
    return total
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_links_all_map_retain_variants(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let counts: map[int32, int32] = {1: 1, 2: 2}
    return counts.get(1, 0) + counts.get(2, 0)
""",
    )

    assert result.returncode == 3, result.stderr


def test_native_compiler_uses_scalar_typeops_for_float_map(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: map[float64, bool] = {1.5: true}
    if values.get(1.5, false) == true:
        return 42
    return 1
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_handles_hash_collisions_and_map_replacement(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: map[int32, int32] = {1: 10, 5: 20, 9: 30}
    values.set(5, 42)
    return values.get(1, 0) + values.get(5, 0) + values.get(9, 0)
""",
    )

    assert result.returncode == 82, result.stderr


def test_native_compiler_hashes_array_and_tuple_map_keys(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let arrays: map[array[int32, 2], int32] = {![1, 2]: 10}
    let pairs: map[tuple[int32, int32], int32] = {(1, 2): 20}
    return arrays.get(![1, 2], 0) + pairs.get((1, 2), 0)
""",
    )

    assert result.returncode == 30, result.stderr


def test_native_compiler_sets_mixed_map_value_type(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: map[float64, bool] = {1.5: false}
    values.set(2.5, true)
    if values.get(2.5, false) == true:
        return 42
    return 1
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_uses_scalar_typeops_for_bool_set_and_map(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: set[bool] = {true, true, false}
    let flags: map[bool, bool] = {true: false}
    let expected: int32 = 2
    if int32(len(values)) == expected:
        if flags.get(true, true) == false:
            return 42
    return 1
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_retains_aliased_map(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let first: map[int32, int32] = {1: 42}
    let second: map[int32, int32] = first
    return second.get(1, 0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_shares_array_alias_mutations(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let first: array[int32, 2] = ![1, 2]
    let second: array[int32, 2] = first
    first.set(0, 42)
    return second.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_managed_list_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make_values() -> list[int32]:
    let values: list[int32] = [42]
    return values

fn main() -> int32:
    let values: list[int32] = make_values()
    return values.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_managed_map_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make_counts() -> map[string, int32]:
    let counts: map[string, int32] = {'answer': 42}
    return counts

fn main() -> int32:
    let counts: map[string, int32] = make_counts()
    return counts.get('answer', 0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_static_array_get_set_and_contains(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: array[int32, 2] = ![7, 35]
    values.set(0, 42)
    if values.contains(35):
        return values.get(0)
    return 1
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_static_array_get_set_accept_int32_variable_index(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: array[int32, 2] = ![7, 35]
    let index: int32 = 1
    values.set(index, 42)
    return values.get(index)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_class_keys_keep_identity_in_set_and_map(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Key:
    value: int32

    fn new(value: int32):
        self.value = value

fn main() -> int32:
    let key: Key = Key(1)
    let keys: set[Key] = {key}
    let values: map[Key, int32] = {key: 42}
    let wrapped: Option[Key] = key
    let wrapped_values: map[Option[Key], int32] = {wrapped: 7}
    if keys.contains(key):
        return values.get(key, 0) + wrapped_values.get(wrapped, 0) - 7
    return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_none_option_class_key_hashing(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Key:
    value: int32

    fn new(value: int32):
        self.value = value

fn main() -> int32:
    let absent: Option[Key] = None
    let keys: set[Option[Key]] = {absent}
    let values: map[Option[Key], int32] = {absent: 42}
    if keys.contains(absent):
        return values.get(absent, 0)
    return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_class_equality_matches_collection_identity(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Key:
    value: int32

    fn new(value: int32):
        self.value = value

fn main() -> int32:
    let key: Key = Key(42)
    let values: array[Key, 1] = ![key]
    let copy: Key = values.get(0)
    if values.contains(key):
        if copy == key:
            return copy.value
    return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_iterates_static_array(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: array[int32, 2] = ![7, 35]
    let total: int32 = 0
    for value in values:
        total += value
    return total
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_static_array_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make_values() -> array[int32, 2]:
    return ![7, 35]

fn main() -> int32:
    let values: array[int32, 2] = make_values()
    return values.get(1)
""",
    )

    assert result.returncode == 35, result.stderr


def test_native_compiler_manages_static_array_class_elements(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32

    fn new(value: int32):
        self.value = value

fn main() -> int32:
    let counter: Counter = Counter(42)
    let values: array[Counter, 1] = ![counter]
    let copy: Counter = values.get(0)
    return copy.value
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_static_array_len_and_contains_false(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: array[int32, 2] = ![7, 35]
    let size: int64 = values.len()
    let one: int64 = 1
    if values.contains(99):
        return 1
    return values.get(size - one)
""",
    )

    assert result.returncode == 35, result.stderr


def test_native_compiler_executes_indexed_static_array_iteration(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: array[int32, 2] = ![7, 35]
    let total: int32 = 0
    for index, value in values:
        total += int32(index) + value
    return total
""",
    )

    assert result.returncode == 43, result.stderr


def test_native_compiler_iterates_array_then_set_in_same_function(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: array[int32, 2] = ![7, 35]
    let total: int32 = 0
    for value in values:
        total += value
    let unique: set[int32] = {7, 35}
    for value in unique:
        total += value
    return total
""",
    )

    assert result.returncode == 84, result.stderr


def test_native_compiler_iterates_array_with_continue_then_set(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: array[int32, 3] = ![7, 35, 5]
    let total: int32 = 0
    for value in values:
        if value == 5:
            continue
        total += value
    let unique: set[int32] = {7, 35}
    for value in unique:
        total += value
    return total
""",
    )

    assert result.returncode == 84, result.stderr


def test_native_compiler_iterates_set_then_array_in_same_function(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let unique: set[int32] = {7, 35}
    let total: int32 = 0
    for value in unique:
        total += value
    let values: array[int32, 2] = ![7, 35]
    for value in values:
        total += value
    return total
""",
    )

    assert result.returncode == 84, result.stderr


@pytest.mark.parametrize("operation", ["get", "set"])
def test_native_compiler_traps_invalid_static_array_index(tmp_path: Path, operation: str) -> None:
    value = "values.get(-1)" if operation == "get" else "values.set(2, 0)"
    result = run_program(
        tmp_path,
        f"""fn main() -> int32:
    let values: array[int32, 2] = ![7, 35]
    {value}
    return 0
""",
    )

    assert result.returncode != 0


# Covers docs/examples/04-expert/26-iterators.sl with None elements.
def test_native_compiler_iterates_none_elements(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn ticks(values: list[None]) -> Iterator[None]:
    return iter(values)

fn main() -> Result[None, PipelineError]:
    let values: list[None] = [None]
    values.append(None)
    print(len(values))
    for tick in ticks(values):
        print('tick')
    return Ok(None)
""",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\ntick\ntick\n"
