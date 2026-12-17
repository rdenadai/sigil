from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_distributes_collection_methods_over_junctions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let groups: any[list[int32]] = any([1, 2], [3, 4])
    print(groups.get(0))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 3)\n"


@E2E_SKIP
def test_native_compiler_reads_collection_fields_through_junctions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Box:
    items: list[int32]

fn main() -> None:
    let boxes: any[Box] = any(Box { items: [1] }, Box { items: [3] })
    print(boxes.items.get(0))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 3)\n"


@E2E_SKIP
def test_native_compiler_reads_entry_members_through_junctions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let pairs: map[int32, int32] = {2: 20, 1: 10}
    for entry in iter(pairs):
        let candidates: any[Entry[int32, int32]] = any(entry)
        print(candidates.key)
        print(candidates.value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2)\nany(20)\nany(1)\nany(10)\n"


@E2E_SKIP
def test_native_compiler_reads_nested_managed_entry_members_through_junctions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    pub value: int32 = 0

    fn new(value: int32) -> Box:
        self.value := value
        return self

fn main() -> Result[None, PipelineError]:
    let pairs: map[int32, Box] = {2: Box(20), 1: Box(10)}
    for entry in iter(pairs):
        let candidates: any[Entry[int32, Box]] = any(entry)
        print(candidates.value.value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(20)\nany(10)\n"


@E2E_SKIP
def test_native_compiler_reads_fields_from_nested_entry_junctions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let pairs: map[int32, int32] = {2: 20}
    for entry in iter(pairs):
        let nested: any[all[Entry[int32, int32]]] = any(all(entry))
        print(nested.key)
        print(nested.value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(2))\nany(all(20))\n"


@E2E_SKIP
def test_native_compiler_retains_managed_collection_method_results(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let groups: any[list[string]] = any(['one'], ['two'])
    let picked: any[string] = groups.get(0)
    print(picked)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any('one', 'two')\n"


@E2E_SKIP
def test_native_compiler_distributes_array_map_and_set_methods(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let arrays: any[array[int32, 2]] = any(![1, 2], ![3, 4])
    let maps: any[map[int32, int32]] = any({1: 10}, {1: 20})
    let sets: any[set[int32]] = any({1, 2}, {3, 4})
    print(arrays.get(0))
    print(maps.get(1, 0))
    print(sets.contains(1))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 3)\nany(10, 20)\nany(true, false)\n"


@E2E_SKIP
def test_native_compiler_distributes_collection_mutators(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let groups: any[list[int32]] = any([1], [2])
    groups.append(3)
    print(groups.get(1))
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Cannot mutate frozen collection members of a junction" in result.stderr


@E2E_SKIP
def test_native_compiler_widens_nested_list_member_elements(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let narrow: all[list[int32]] = all([-2, 2], [3])
    let widened: any[all[list[int64]]] = any(narrow)
    print(widened.get(0))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(-2, 3))\n"


@E2E_SKIP
def test_native_compiler_retypes_empty_list_and_preserves_source(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let source: list[int32] = [-2]
    let empty: list[int32] = []
    let narrow: all[list[int32]] = all(source, empty)
    let widened: any[all[list[int64]]] = any(narrow)
    print(widened.len())
    print(source.get(0))
    source.append(7)
    print(source.get(1))
    print(widened.len())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(1, 0))\n-2\n7\nany(all(1, 0))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_list_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn make() -> any[all[list[Base]]]:
    let narrow: all[list[Derived]] = all([Derived()], [Derived()])
    return any(narrow)

fn main() -> None:
    let values: any[all[list[Base]]] = make()
    print(values.get(0).current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(2, 2))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_list_generic_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

    pub fn current(self) -> int32:
        return 1

class Child[U](Base[U]):
    fn new(stored: U):
        super(stored)

    override pub fn current(self) -> int32:
        return 2

fn make() -> any[all[list[Base[int32]]]]:
    let narrow: all[list[Child[int32]]] = all([Child[int32](7)])
    return any(narrow)

fn main() -> None:
    let values: any[all[list[Base[int32]]]] = make()
    print(values.get(0).current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(2))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_list_option_elements(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let some: Option[int32] = int32(2)
    let absent: Option[int32] = None
    let narrow: all[list[Option[int32]]] = all([some], [absent])
    let widened: any[all[list[Option[int64]]]] = any(narrow)
    let expected: Option[int64] = int64(2)
    print(widened.get(0) == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_list_result_elements(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let ok: Result[int32, string] = Ok(int32(2))
    let err: Result[int32, string] = Err('bad')
    let narrow: all[list[Result[int32, string]]] = all([ok], [err])
    let widened: any[all[list[Result[int64, string]]]] = any(narrow)
    let expected_ok: Result[int64, string] = Ok(int64(2))
    let expected_err: Result[int64, string] = Err('bad')
    let reference: all[Result[int64, string]] = all(expected_ok, expected_err)
    let other: any[all[Result[int64, string]]] = any(reference)
    print(widened.get(0) == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_set_member_elements(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let filled: set[int32] = {-2, 3}
    let empty: set[int32] = {}
    let narrow: all[set[int32]] = all(filled, empty)
    let widened: any[all[set[int64]]] = any(narrow)
    print(widened.contains(int64(-2)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_set_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn main() -> None:
    let value: Derived = Derived()
    let source: set[Derived] = {value}
    let narrow: all[set[Derived]] = all(source)
    let widened: any[all[set[Base]]] = any(narrow)
    print(widened.len())
    print(widened.contains(value))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(1))\nany(all(true))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_set_option_elements(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let some: Option[int32] = int32(2)
    let absent: Option[int32] = None
    let narrow: all[set[Option[int32]]] = all({some}, {absent})
    let widened: any[all[set[Option[int64]]]] = any(narrow)
    let expected: Option[int64] = int64(2)
    print(widened.contains(expected))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_array_member_elements(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let first: array[int32, 2] = ![-2, 3]
    let second: array[int32, 2] = ![-4, 5]
    let narrow: all[array[int32, 2]] = all(first, second)
    let widened: any[all[array[int64, 2]]] = any(narrow)
    print(widened.get(0))
    print(first.get(0))
    let empty: array[int32, 0] = ![]
    let narrow_empty: all[array[int32, 0]] = all(empty)
    let widened_empty: any[all[array[int64, 0]]] = any(narrow_empty)
    print(widened_empty.len())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(-2, -4))\n-2\nany(all(0))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_array_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn make() -> any[all[array[Base, 1]]]:
    let narrow: all[array[Derived, 1]] = all(![Derived()])
    return any(narrow)

fn main() -> None:
    let values: any[all[array[Base, 1]]] = make()
    print(values.get(0).current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(2))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_map_keys_and_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let filled: map[int32, int32] = {1: -2, 3: 4}
    let empty: map[int32, int32] = {}
    let narrow: all[map[int32, int32]] = all(filled, empty)
    let widened: any[all[map[int64, int64]]] = any(narrow)
    print(widened.get(int64(1), int64(0)))
    filled.set(1, -3)
    print(filled.get(1, 0))
    print(widened.get(int64(1), int64(0)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(-2, 0))\n-3\nany(all(-2, 0))\n"


@E2E_SKIP
def test_native_compiler_rejects_map_key_collision_after_junction_retype(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let first: int64 = int64(1) << int64(53)
    let values: map[int64, int32] = {}
    values.set(first, 1)
    values.set(first + int64(1), 2)
    let narrow: all[map[int64, int32]] = all(values)
    let widened: any[all[map[float64, int32]]] = any(narrow)
    print(true)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Map retype produced duplicate key" in result.stderr


@E2E_SKIP
def test_native_compiler_widens_nested_iterator_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn first(cursor: Iterator[int64]) -> Result[int64, PipelineError]:
    for item in cursor:
        return Ok(item)
    return Ok(int64(0))

fn main() -> None:
    let source: list[int32] = [1, 2]
    let cursor: Iterator[int32] = iter(source)
    let narrow: all[Iterator[int32]] = all(cursor)
    let widened: any[all[Iterator[int64]]] = any(narrow)
    let expected: Result[int64, PipelineError] = Ok(int64(1))
    print(first(widened) == expected)
    let second: Result[Option[int32], PipelineError] = Ok(int32(2))
    print(next(cursor) == second)
    let exhausted: Result[int64, PipelineError] = Ok(int64(0))
    print(first(widened) == exhausted)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true))\ntrue\nany(all(true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_iterator_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn current(cursor: Iterator[Base]) -> Result[int32, PipelineError]:
    for item in cursor:
        return Ok(item.current())
    return Ok(int32(0))

fn main() -> None:
    let source: list[Derived] = [Derived()]
    let cursor: Iterator[Derived] = iter(source)
    let narrow: all[Iterator[Derived]] = all(cursor)
    let widened: any[all[Iterator[Base]]] = any(narrow)
    let expected: Result[int32, PipelineError] = Ok(int32(2))
    print(current(widened) == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true))\n"


@E2E_SKIP
def test_native_compiler_retypes_map_with_unchanged_key_or_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let named: map[string, int32] = {'a': -2}
    let named_source: all[map[string, int32]] = all(named)
    let named_wide: any[all[map[string, int64]]] = any(named_source)
    print(named_wide.get('a', int64(0)))
    let indexed: map[int32, int32] = {1: 2}
    let indexed_source: all[map[int32, int32]] = all(indexed)
    let indexed_wide: any[all[map[int64, int32]]] = any(indexed_source)
    print(indexed_wide.get(int64(1), int32(0)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(-2))\nany(all(2))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_map_class_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn make() -> any[all[map[string, Base]]]:
    let source: map[string, Derived] = {'item': Derived()}
    let narrow: all[map[string, Derived]] = all(source)
    return any(narrow)

fn main() -> None:
    let values: any[all[map[string, Base]]] = make()
    print(values.get('item', Base()).current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(2))\n"


@E2E_SKIP
def test_native_compiler_rejects_mutable_junction_members_as_map_keys(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: list[int32] = [1]
    let key: any[list[int32]] = any(values)
    let table: map[any[list[int32]], int32] = {key: 1}
    values.append(2)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "not hashable" in result.stderr
