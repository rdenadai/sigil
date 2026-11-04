import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, ROOT, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_accepts_none_as_junction_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    print(any(None))
    let optional: any[Option[int32]] = any(None)
    print(optional == optional)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(none)\nany(true)\n"


@E2E_SKIP
def test_native_compiler_returns_none_write_as_option_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    extra: Option[int32] = 1

    pub fn empty(self) -> bool:
        let absent: Option[int32] = None
        return self.extra == absent

fn main() -> None:
    let boxes: any[Box] = any(Box())
    let saved: Option[int32] = (boxes.extra := None)
    let absent: Option[int32] = None
    print(saved == absent)
    print(boxes.empty())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\nany(true)\n"


@E2E_SKIP
def test_native_compiler_rejects_different_junction_member_method_defaults(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class First:
    pub fn value(self, amount: int32 = 1) -> int32:
        return amount

class Second:
    pub fn value(self, amount: int32 = 2) -> int32:
        return amount

fn main() -> None:
    let values: any[First, Second] = any(First(), Second())
    print(values.value())
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Junction methods require identical defaults for omitted arguments" in result.stderr


@E2E_SKIP
def test_native_compiler_dispatches_protocol_fields_and_methods_on_junctions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    value: int32
    fn get(self) -> int32

class First:
    pub value: int32 = 11

    pub fn get(self) -> int32:
        return self.value

class Second:
    pub value: int32 = 22

    pub fn get(self) -> int32:
        return self.value

fn main() -> None:
    let values: any[HasValue] = any(First(), Second())
    let fields: any[int32] = values.value
    let results: any[int32] = values.get()
    values.value := 33
    print(fields)
    print(results)
    print(values.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 22)\nany(11, 22)\nany(33, 33)\n"


@E2E_SKIP
def test_native_compiler_writes_to_retyped_protocol_junction_snapshot(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    value: int32

class Box:
    pub value: int32 = 1

fn main() -> None:
    let box: Box = Box()
    let source: any[Box] = any(box)
    let converted: any[HasValue] = source
    converted.value := 2
    print(source.value)
    print(converted.value)
    print(box.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\nany(2)\n1\n"


@E2E_SKIP
def test_native_compiler_snapshots_direct_protocol_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    value: int32

class Box:
    pub value: int32 = 1

fn main() -> None:
    let source: HasValue = Box()
    let values: any[HasValue] = any(source)
    source.value := 4
    values.value := 5
    print(source.value)
    print(values.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "4\nany(5)\n"


@E2E_SKIP
def test_native_compiler_preserves_protocol_identity_across_junction_snapshots(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    value: int32

class Box:
    pub value: int32 = 1

fn main() -> None:
    let source: HasValue = Box()
    let first: any[HasValue] = any(source)
    let second: any[HasValue] = any(source)
    let values: set[any[HasValue]] = {first}
    print(values.contains(second))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_preserves_record_protocol_identity_across_junction_snapshots(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    value: int32

record Box:
    value: int32

fn main() -> None:
    let source: HasValue = Box { value: 1 }
    let first: any[HasValue] = any(source)
    let second: any[HasValue] = any(source)
    let values: set[any[HasValue]] = {first}
    print(values.contains(second))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_distributes_protocol_method_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Adder:
    fn add(self, amount: int32) -> int32

class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1

fn main() -> None:
    let counter: Adder = Counter()
    print(counter.add(any(1, 2)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2, 3)\n"


@E2E_SKIP
def test_native_compiler_snapshots_protocol_fields_before_retyping_class_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    value: int32

protocol HasInner:
    inner: HasValue

class Inner:
    pub value: int32 = 1

class Box:
    pub inner: HasValue

    fn new(inner: HasValue) -> Box:
        self.inner = inner
        return self

fn main() -> None:
    let inner: Inner = Inner()
    let source: any[Box] = any(Box(inner))
    inner.value := 3
    let converted: any[HasInner] = source
    converted.inner.value := 7
    print(inner.value)
    print(source.inner.value)
    print(converted.inner.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\nany(1)\nany(7)\n"


@E2E_SKIP
def test_native_compiler_snapshots_record_backed_protocol_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Sized:
    length: int32

record Dimensions:
    length: int32

class Holder:
    pub item: Sized

    fn new(item: Sized) -> Holder:
        self.item = item
        return self

fn main() -> None:
    let values: any[Holder] = any(Holder(Dimensions { length: 9 }))
    print(values.item.length)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(9)\n"


@E2E_SKIP
def test_native_compiler_rejects_cyclic_protocol_snapshot_without_stack_overflow(tmp_path: Path) -> None:
    source = tmp_path / "cycle.sl"
    source.write_text(
        """protocol HasValue:
    value: int32

class Seed:
    pub value: int32 = 0

class Node:
    pub value: int32 = 1
    pub next: HasValue

    fn new(next: HasValue) -> Node:
        self.next = next
        return self

fn main() -> None:
    let first: Node = Node(Seed())
    let reference: HasValue = first
    first.next := reference
    let values: any[Node] = any(first)
    print(values.value)
""",
        encoding="utf-8",
    )
    build_dir = tmp_path / "build"
    compiled = subprocess.run(
        [sys.executable, "-m", "src.main", str(source), "--build-dir", str(build_dir)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert compiled.returncode == 0, compiled.stderr
    executed = subprocess.run(
        [build_dir / "cycle"], cwd=ROOT, capture_output=True, text=True, check=False, timeout=5
    )
    assert executed.returncode != 0
    assert "Cyclic class snapshot" in executed.stderr


@E2E_SKIP
def test_native_compiler_handles_recursive_class_in_protocol_witness(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    value: int32

class Node:
    pub value: int32 = 1
    next: Option[Node]

fn main() -> None:
    let value: HasValue = Node()
    print(value.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


@E2E_SKIP
def test_native_compiler_rejects_protocol_junction_write_on_external_frozen_snapshot(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    value: int32

class Box:
    pub value: int32 = 1

fn main() -> Result[None, PipelineError]:
    let original: Box = Box()
    let snapshots: tuple[Box, ...] = (original,)
    for frozen in iter(snapshots):
        let reference: HasValue = frozen
        let views: any[HasValue] = any(reference)
        views.value := 2
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert (tmp_path / "build" / "program").is_file(), result.stderr
    assert result.returncode == -signal.SIGILL, result.stderr


@E2E_SKIP
def test_native_compiler_passes_distributed_class_members_to_protocol_parameters(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn current(self) -> int32

class First:
    pub fn current(self) -> int32:
        return 1

class Second:
    pub fn current(self) -> int32:
        return 2

fn read(value: HasValue) -> int32:
    return value.current()

fn main() -> None:
    let values: any[First, Second] = any(First(), Second())
    print(read(values))
    let operation: Callable[HasValue, int32] = read
    let actions: any[Callable[HasValue, int32]] = any(operation)
    print(actions(values))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany(1, 2)\n"


@E2E_SKIP
def test_native_compiler_rejects_distributed_record_to_protocol_without_lowering(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Container:
    value: int32

record Box:
    value: int32

fn read(value: Container) -> int32:
    return value.value

fn main() -> None:
    let boxes: any[Box] = any(Box { value: 1 }, Box { value: 2 })
    print(read(boxes))
""",
    )

    assert result.returncode != 0
    assert "Distributed record members cannot be converted to protocol parameters" in result.stderr


@E2E_SKIP
def test_native_compiler_tries_later_junction_alternative_after_protocol_mismatch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn current(self) -> int32

class Counter:
    pub fn current(self) -> int32:
        return 7

fn main() -> None:
    let mixed: any[HasValue, int32] = any(1, Counter())
    let narrow: any[int32] = any(2)
    let widened: any[HasValue, int32] = narrow
    let count: int32 = 0
    for member in mixed:
        count += 1
    for member in widened:
        count += 1
    print(count)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n"


@E2E_SKIP
def test_native_compiler_dispatches_many_junction_method_cases(tmp_path: Path) -> None:
    classes = "\n\n".join(
        f"class Item{index}:\n    pub fn value(self) -> int32:\n        return {index}" for index in range(1, 9)
    )
    items = ", ".join(f"Item{index}()" for index in range(1, 9))
    result = run_program(
        tmp_path,
        f"""protocol Value:
    fn value(self) -> int32

{classes}

fn main() -> None:
    let values: any[Value] = any({items})
    print(values.value())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2, 3, 4, 5, 6, 7, 8)\n"


@E2E_SKIP
def test_native_compiler_dispatches_distinct_junction_method_signatures(tmp_path: Path) -> None:
    classes = "\n\n".join(
        f"class Item{index}:\n    pub fn value(self) -> int32:\n        return {index}" for index in range(1, 9)
    )
    types = ", ".join(f"Item{index}" for index in range(1, 9))
    items = ", ".join(f"Item{index}()" for index in range(1, 9))
    result = run_program(
        tmp_path,
        f"""{classes}

fn main() -> None:
    let values: any[{types}] = any({items})
    print(values.value())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2, 3, 4, 5, 6, 7, 8)\n"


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
def test_native_compiler_reads_fields_from_nested_class_junctions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    pub value: int32 = 0

    fn new(value: int32) -> Box:
        self.value := value
        return self

fn main() -> None:
    let nested: any[all[Box]] = any(all(Box(1), Box(2)))
    print(nested.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(1, 2))\n"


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
def test_native_compiler_postfix_updates_only_junction_binding(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2)
    let alias: any[int32] = values
    let before: any[int32] = values++
    print(before)
    print(values)
    print(alias)
    values--
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany(2, 3)\nany(1, 2)\nany(1, 2)\n"


@E2E_SKIP
def test_native_compiler_postfix_preserves_nested_junction_modes(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[all[int32]] = any(all(1, 2))
    let before: any[all[int32]] = values++
    print(before)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(1, 2))\nany(all(2, 3))\n"


@E2E_SKIP
def test_native_compiler_postfix_handles_float_and_complex_junction_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let decimals: all[float64] = all(float64(1.5))
    print(decimals--)
    print(decimals)
    let values: any[complex] = any(complex(real=1.0, imag=2.0))
    let alias: any[complex] = values
    print(values++)
    print(values)
    print(alias)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "all(1.5)\nall(0.5)\nany(1+2i)\nany(2+2i)\nany(1+2i)\n"


@E2E_SKIP
def test_native_compiler_rejects_postfix_overflow_on_junction_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int8] = any(int8(127))
    values++
""",
        capture_native_output=True,
    )

    assert result.returncode != 0


@E2E_SKIP
def test_native_compiler_postfix_updates_global_and_captured_junction_bindings(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let values: any[int32] = any(1)

fn main() -> None:
    print(values++)
    print(values)
    let current: any[int32] = any(2)
    fn advance() -> any[int32]:
        return current++
    print(advance())
    print(advance())
    print(current)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\nany(2)\nany(2)\nany(3)\nany(2)\n"


@E2E_SKIP
def test_native_compiler_postfix_updates_qualified_module_junction_binding(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        "export let values: any[int32] = any(1, 2)\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """import state

fn main() -> None:
    let snapshot: any[int32] = state.values
    print(state.values++)
    print(state.values)
    print(snapshot)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany(2, 3)\nany(1, 2)\n"


@E2E_SKIP
def test_native_compiler_rejects_postfix_on_constant_module_junction(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        "export const values: any[int32] = any(1)\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """import state

fn main() -> None:
    state.values++
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Postfix increment requires mutable module junction" in result.stderr


@E2E_SKIP
def test_native_compiler_postfix_updates_junction_class_field_binding(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Holder:
    pub values: any[int32] = any(1, 2)

fn main() -> None:
    let holder: Holder = Holder()
    let alias: any[int32] = holder.values
    print(holder.values++)
    print(holder.values)
    print(alias)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany(2, 3)\nany(1, 2)\n"


@E2E_SKIP
def test_native_compiler_postfix_updates_junction_protocol_field_binding(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValues:
    values: any[int32]

class Holder:
    pub values: any[int32] = any(1, 2)

fn main() -> None:
    let holder: HasValues = Holder()
    let alias: any[int32] = holder.values
    print(holder.values++)
    print(holder.values)
    print(alias)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany(2, 3)\nany(1, 2)\n"


@E2E_SKIP
def test_native_compiler_uses_leftmost_mode_for_mixed_junction_operands(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    print(any(1, 2) + all(10, 20))
    print(all(1, 2) + any(10, 20))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 21, 12, 22)\nall(11, 21, 12, 22)\n"


@E2E_SKIP
def test_native_compiler_dispatches_many_binary_junction_cases(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let left: any[int32, int32, int32] = any(1, 2, 3)
    let right: any[int32, int32, int32] = any(10, 20, 30)
    print(left + right)
    let flags: any[bool, bool, bool, bool, bool, bool, bool, bool] = any(true, false, true, false, true, false, true, false)
    print(not flags)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert (
        result.stdout
        == "any(11, 21, 31, 12, 22, 32, 13, 23, 33)\nany(false, true, false, true, false, true, false, true)\n"
    )


@E2E_SKIP
def test_native_compiler_dispatches_many_junction_write_cases(tmp_path: Path) -> None:
    classes = "\n\n".join(f"class Item{index}:\n    value: int32 = 0" for index in range(1, 9))
    types = ", ".join(f"Item{index}" for index in range(1, 9))
    values = ", ".join(f"Item{index}()" for index in range(1, 9))
    result = run_program(
        tmp_path,
        f"""{classes}

fn main() -> None:
    let values: any[{types}] = any({values})
    values.value := 5
    print(values.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(5, 5, 5, 5, 5, 5, 5, 5)\n"


@E2E_SKIP
def test_native_compiler_reads_nested_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Inner:
    value: int32
    name: string

record Outer:
    inner: any[Inner]

fn main() -> None:
    let outers: any[Outer] = any(Outer { inner: any(Inner { value: 1, name: 'one' }, Inner { value: 2, name: 'two' }) }, Outer { inner: any(Inner { value: 3, name: 'three' }, Inner { value: 4, name: 'four' }) })
    print(outers.inner.value)
    print(outers.inner.name)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(any(1, 2), any(3, 4))\nany(any('one', 'two'), any('three', 'four'))\n"


@E2E_SKIP
def test_native_compiler_calls_methods_through_chained_junction_receivers(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 7

class Box:
    pub fn make(self) -> Counter:
        return Counter()

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    print(boxes.make().current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_reads_field_after_nested_junction_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 7

class Box:
    pub fn make(self) -> Counter:
        return Counter()

fn main() -> None:
    let boxes: any[all[Box], Box] = any(all(Box(), Box()), Box())
    print(boxes.make().value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(7, 7), 7)\n"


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
def test_native_compiler_coerces_scalar_class_in_distributed_free_call(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn accepts(value: Base, amount: int32) -> bool:
    return value.current() == amount + 1

fn main() -> None:
    let value: Derived = Derived()
    let amounts: any[int32] = any(1, 2)
    print(accepts(value, amounts))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false)\n"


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
def test_native_compiler_retypes_ternary_junction_branches(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let source: any[int32] = any(1)
    let widened: any[int64] = true ? source : any(int64(2))
    let expected: any[int64] = any(int64(1))
    print(widened == expected)
    let other: any[int64] = false ? any(int64(2)) : source
    print(other == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true)\nany(true)\n"


@E2E_SKIP
def test_native_compiler_wraps_junction_literal_in_option(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let wrapped: Option[any[int32]] = any(1)
    let raw: any[int32] = any(1)
    let expected: Option[any[int32]] = raw
    print(wrapped == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_rejects_unlowerable_junction_inside_option(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let raw: any[int32] = any(1)
    let source: Option[any[int32]] = raw
    let widened: Option[any[int64]] = source
""",
    )

    assert result.returncode != 0
    assert "Cannot assign Option[any[int32]] to Option[any[int64]]" in result.stderr


@E2E_SKIP
def test_native_compiler_stores_range_values_and_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    for item in range(2):
        print(item)
    let stored = 1..=3
    for item in stored:
        print(item)
    let called = range(4, 6)
    for item in called:
        print(item)
    let ranges = any(1..3, 3..5)
    print(ranges == ranges)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n1\n1\n2\n3\n4\n5\nany(true, false, false, true)\n"


@E2E_SKIP
def test_native_compiler_returns_inclusive_range_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make() -> range[int32]:
    return 1..=3

fn checksum(span: range[int32]) -> int32:
    let total: int32 = 0
    for item in span:
        total := total * 10 + item
    return total

fn main() -> None:
    let stored: range[int32] = make()
    for item in stored:
        print(item)
    let values: any[range[int32]] = any(stored)
    print(checksum(values))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n3\nany(123)\n"


@E2E_SKIP
def test_native_compiler_stores_small_integer_range_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn signed_range() -> range[int8]:
    return int8(1)..=int8(3)

fn unsigned_range() -> range[byte]:
    return byte(1)..=byte(3)

fn checksum_signed(span: range[int8]) -> int32:
    let total: int32 = 0
    for item in span:
        total := total * 10 + int32(item)
    return total

fn checksum_unsigned(span: range[byte]) -> int32:
    let total: int32 = 0
    for item in span:
        total := total * 10 + int32(item)
    return total

fn main() -> None:
    let signed: range[int8] = signed_range()
    for value in signed:
        print(value)
    let signed_cursor: Iterator[int8] = iter(signed)
    print(next(signed_cursor) == Ok(int8(1)))
    let signed_junction: any[range[int8]] = any(signed)
    print(checksum_signed(signed_junction))
    let unsigned: range[byte] = unsigned_range()
    for value in unsigned:
        print(value)
    let unsigned_cursor: Iterator[byte] = iter(unsigned)
    print(next(unsigned_cursor) == Ok(byte(1)))
    let unsigned_junction: any[range[byte]] = any(unsigned)
    print(checksum_unsigned(unsigned_junction))
    let high_bytes: range[byte] = byte(254)..=byte(255)
    for value in high_bytes:
        print(value)
    let high_cursor: Iterator[byte] = iter(high_bytes)
    print(next(high_cursor) == Ok(byte(254)))
    for value in byte(255)..=byte(255):
        print(value)
    for value in byte(255)..=byte(254):
        print(value)
    let direct_byte_cursor: Iterator[byte] = iter(byte(255)..=byte(254))
    print(next(direct_byte_cursor) == Ok(byte(255)))
    let low_signed: range[int8] = (int8(-127) - int8(1))..=int8(-127)
    for value in low_signed:
        print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n3\ntrue\nany(123)\n1\n2\n3\ntrue\nany(123)\n254\n255\ntrue\n255\n255\n254\ntrue\n-128\n-127\n"


@E2E_SKIP
def test_native_compiler_stores_int64_range_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make() -> range[int64]:
    let lower: int64 = int64(2147483647) + int64(1)
    return lower..=lower + int64(2)

fn total(span: range[int64]) -> int64:
    let sum: int64 = int64(0)
    for item in span:
        sum += item
    return sum

fn main() -> None:
    let stored: range[int64] = make()
    for item in stored:
        print(item)
    let cursor: Iterator[int64] = iter(stored)
    let first: Result[Option[int64], PipelineError] = next(cursor)
    let expected: Result[Option[int64], PipelineError] = Ok(int64(2147483647) + int64(1))
    print(first == expected)
    let ranges: any[range[int64]] = any(stored)
    print(total(ranges))
    let descending: range[int64] = int64(-2147483647)..=int64(-2147483647) - int64(2)
    for item in descending:
        print(item)
    let reverse_cursor: Iterator[int64] = iter(descending)
    print(next(reverse_cursor) == Ok(int64(-2147483647)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2147483648\n2147483649\n2147483650\ntrue\nany(6442450947)\n-2147483647\n-2147483648\n-2147483649\ntrue\n"


@E2E_SKIP
def test_native_compiler_exhausts_int64_ranges_at_integer_limits(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let upper: int64 = ((int64(1) << int64(62)) - int64(1)) * int64(2) + int64(1)
    let lower: int64 = -upper - int64(1)
    let ascending: range[int64] = (upper - int64(1))..=upper
    let descending: range[int64] = (lower + int64(1))..=lower
    for value in ascending:
        print(value)
    for value in descending:
        print(value)
    let done: Result[Option[int64], PipelineError] = Ok(None)
    let up: Iterator[int64] = iter(ascending)
    print(next(up) == Ok(upper - int64(1)))
    print(next(up) == Ok(upper))
    print(next(up) == done)
    let down: Iterator[int64] = iter(descending)
    print(next(down) == Ok(lower + int64(1)))
    print(next(down) == Ok(lower))
    print(next(down) == done)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "9223372036854775806\n9223372036854775807\n-9223372036854775807\n-9223372036854775808\n"
        "true\ntrue\ntrue\ntrue\ntrue\ntrue\n"
    )


@E2E_SKIP
def test_native_compiler_stores_callable_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let operation: Callable[int32, int32] = increment
    let actions: any[Callable[int32, int32]] = any(operation)
    print(true)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_invokes_callable_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let operation: Callable[int32, int32] = increment
    let actions: any[Callable[int32, int32]] = any(operation, operation)
    print(actions(5))
    print(actions(any(1, 2)))
    let nested: any[all[int32]] = any(all(1, 2))
    print(actions(nested))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6, 6)\nany(2, 3, 2, 3)\nany(all(2, 3), all(2, 3))\n"


@E2E_SKIP
def test_native_compiler_invokes_distinct_callable_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn double(value: int32) -> int32:
    return value * 2

fn main() -> None:
    let actions: any[Callable[int32, int32]] = any(increment, double)
    print(actions(5))
    print(actions == actions)
    let inferred = any(increment, double)
    print(inferred(5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6, 10)\nany(true, false, false, true)\nany(6, 10)\n"


@E2E_SKIP
def test_native_compiler_evaluates_named_callable_junction_arguments_in_source_order(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let evaluations: int32 = 0

fn mark(value: int32) -> int32:
    evaluations := evaluations * 10 + value
    return value

fn combine(left: int32, right: int32) -> int32:
    return left * 10 + right

fn main() -> None:
    let actions = any(combine)
    print(actions(right=mark(2), left=mark(1)))
    print(evaluations)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(12)\n21\n"


@E2E_SKIP
def test_native_compiler_binds_named_arguments_in_nested_callable_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn combine(left: int32, right: int32) -> int32:
    return left * 10 + right

fn main() -> None:
    let actions = any(all(combine))
    print(actions(right=2, left=1))
    print(actions(right=any(3, 4), left=any(1, 2)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(12))\nany(all(13), all(23), all(14), all(24))\n"


@E2E_SKIP
def test_native_compiler_rejects_callable_junction_parameter_dependent_default(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32 = left + 1) -> int32:
    return left + right

fn main() -> None:
    let actions = any(add)
    print(actions(1))
""",
    )

    assert result.returncode != 0
    assert "Callable junctions cannot use parameter-dependent defaults" in result.stderr


@E2E_SKIP
def test_native_compiler_uses_independent_callable_junction_default(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32 = 2) -> int32:
    return left + right

fn main() -> None:
    let actions = any(all(add))
    print(actions(1))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(3))\n"


@E2E_SKIP
def test_native_compiler_uses_matching_callable_junction_defaults(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn first(value: int32 = 1) -> int32:
    return value

fn second(value: int32 = 1) -> int32:
    return value + 1

fn main() -> None:
    let actions = any(first, second)
    print(actions())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_invokes_nested_callable_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn double(value: int32) -> int32:
    return value * 2

fn main() -> None:
    let one: Callable[int32, int32] = increment
    let two: Callable[int32, int32] = double
    let actions: any[all[Callable[int32, int32]], Callable[int32, int32]] = any(all(one, two), two)
    print(actions(5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(6, 10), 10)\n"


@E2E_SKIP
def test_native_compiler_returns_nested_capturing_callable_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make() -> any[all[Callable[int32, int32]]]:
    let offset: list[int32] = [5]
    fn add(value: int32) -> int32:
        return value + offset.get(0)
    let operation: Callable[int32, int32] = add
    return any(all(operation, operation))

fn main() -> None:
    let actions: any[all[Callable[int32, int32]]] = make()
    print(actions(1))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(6, 6))\n"


@E2E_SKIP
def test_native_compiler_distributes_callable_junction_arguments_cartesian(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn combine(left: int32, right: int32) -> int32:
    return left * 10 + right

fn main() -> None:
    let operation: Callable[int32, int32, int32] = combine
    let actions: all[Callable[int32, int32, int32]] = all(operation, operation)
    let left: any[int32] = any(1, 2)
    let right: all[int32] = all(3, 4)
    print(actions(left, right))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "all(13, 14, 23, 24, 13, 14, 23, 24)\n"


@E2E_SKIP
def test_native_compiler_invokes_distinct_callable_signatures(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn echo(value: string) -> string:
    return value

fn main() -> None:
    let numeric: Callable[int32, int32] = increment
    let textual: Callable[string, string] = echo
    let numbers: any[Callable[int32, int32]] = any(numeric)
    let strings: any[Callable[string, string]] = any(textual)
    print(numbers(1))
    print(strings('x'))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2)\nany('x')\n"


@E2E_SKIP
def test_native_compiler_rejects_incompatible_callable_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn echo(value: string) -> string:
    return value

fn main() -> None:
    let actions: any[Callable[int32, int32], Callable[string, string]] = any(increment, echo)
    print(actions(5))
""",
    )

    assert result.returncode != 0
    assert "Callable junction members require compatible signatures" in result.stderr


@E2E_SKIP
def test_native_compiler_invokes_capturing_callable_junction_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let offset: list[int32] = [5]
    fn add(value: int32) -> int32:
        return value + offset.get(0)

    let operation: Callable[int32, int32] = add
    let actions: any[Callable[int32, int32]] = any(operation)
    print(actions(1))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
def test_native_compiler_returns_capturing_callable_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make() -> any[Callable[int32, int32]]:
    let offset: list[int32] = [5]
    fn add(value: int32) -> int32:
        return value + offset.get(0)
    let operation: Callable[int32, int32] = add
    return any(operation)

fn main() -> None:
    let actions: any[Callable[int32, int32]] = make()
    print(actions(1))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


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
def test_native_compiler_calls_methods_through_junction_member_fields(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 7

class Box:
    pub counter: Counter = Counter()

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    print(boxes.counter.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_calls_methods_through_nested_junction_fields_once(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1

class Box:
    pub counters: any[Counter] = any(Counter(), Counter())

class Outer:
    pub box: Box = Box()

fn amount() -> int32:
    print('argument')
    return 5

fn main() -> None:
    let outers: any[Outer] = any(Outer(), Outer())
    print(outers.box.counters.add(amount()))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "argument\nany(any(6, 6), any(6, 6))\n"


@E2E_SKIP
def test_native_compiler_specializes_methods_through_junction_member_fields(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn echo[T](self, value: T) -> T:
        return value

class Box:
    pub counter: Counter = Counter()

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    print(boxes.counter.echo[int32](7))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_compounds_junction_fields_per_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

fn amount() -> int32:
    print('rhs')
    return 3

fn main() -> None:
    let counters: any[Counter] = any(Counter(1), Counter(2))
    counters.value += amount()
    print(counters.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "rhs\nany(4, 5)\n"


@E2E_SKIP
def test_native_compiler_returns_compound_junction_field_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

fn main() -> None:
    let counters: any[Counter] = any(Counter(1), Counter(2))
    let amount: int32 = 3
    let updated: any[int32] = (counters.value += amount)
    print(updated)
    print(counters.value += 1)
    print(counters.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(4, 5)\nany(5, 6)\nany(5, 6)\n"


@E2E_SKIP
def test_native_compiler_rejects_incompatible_heterogeneous_compounds(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class CountInt:
    pub value: int32 = 1

class CountFloat:
    pub value: float64 = 1.5

fn main() -> None:
    let counters: any[CountInt, CountFloat] = any(CountInt(), CountFloat())
    print(counters.value += 1)
    print(counters.value)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Cannot perform operation '+' between float64 and int32" in result.stderr


@E2E_SKIP
def test_native_compiler_compounds_nested_junction_fields(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Inner:
    pub value: int32 = 0

    fn new(value: int32) -> Inner:
        self.value := value
        return self

class Box:
    pub inner: Inner = Inner(0)

    fn new(value: int32) -> Box:
        self.inner := Inner(value)
        return self

fn main() -> None:
    let boxes: any[Box] = any(Box(1), Box(2))
    let updated: any[int32] = boxes.inner.value += 1
    print(updated)
    print(boxes.inner.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2, 3)\nany(2, 3)\n"


@E2E_SKIP
def test_native_compiler_compound_result_uses_receiver_before_rhs_reassignment(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

let counters: any[Counter] = any(Counter(1), Counter(2))

fn replace() -> int32:
    counters := any(Counter(10))
    return 3

fn main() -> None:
    let original: any[Counter] = counters
    let updated: any[int32] = (counters.value += replace())
    print(updated)
    print(original.value)
    print(counters.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(4, 5)\nany(4, 5)\nany(10)\n"


@E2E_SKIP
def test_native_compiler_compound_snapshots_field_value_before_rhs_mutation(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

let counters: any[Counter] = any(Counter(1))

fn reset() -> int32:
    print('rhs')
    counters.value := 10
    return 3

fn main() -> None:
    let updated: any[int32] = (counters.value += reset())
    print(updated)
    print(counters.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "rhs\nany(4)\nany(4)\n"


@E2E_SKIP
def test_native_compiler_compounds_protocol_junction_fields(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    value: int32

class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

fn main() -> None:
    let counters: any[HasValue] = any(Counter(1), Counter(2))
    counters.value += 3
    print(counters.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(4, 5)\n"


@E2E_SKIP
def test_native_compiler_checks_byte_overflow_in_junction_field_compound(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Meter:
    pub value: byte = byte(255)

fn main() -> None:
    let meters: any[Meter] = any(Meter())
    meters.value += byte(1)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert result.stderr == ""


@E2E_SKIP
def test_native_compiler_shifts_byte_junction_field_unsigned(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Meter:
    pub value: byte = byte(128)

fn main() -> None:
    let meters: any[Meter] = any(Meter(), Meter())
    meters.value >>= byte(1)
    print(meters.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(64, 64)\n"


@E2E_SKIP
def test_native_compiler_compounds_option_payloads_in_junction_fields(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Meter:
    pub value: Option[int32]

    fn new(value: int32) -> Meter:
        self.value = value
        return self

fn main() -> None:
    let meters: any[Meter] = any(Meter(1), Meter(2))
    let updated: any[Option[int32]] = (meters.value += 1)
    let expected: Option[int32] = 2
    print(updated == expected)
    print(meters.value == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false)\nany(true, false)\n"


@E2E_SKIP
def test_native_compiler_compounds_option_payloads_through_protocol_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    value: Option[int32]

class Meter:
    pub value: Option[int32]

    fn new(value: int32) -> Meter:
        self.value = value
        return self

fn main() -> None:
    let meters: any[HasValue] = any(Meter(1), Meter(2))
    meters.value += 1
    let expected: Option[int32] = 2
    print(meters.value == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false)\n"


@E2E_SKIP
def test_native_compiler_traps_compound_option_none_in_junction_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Meter:
    pub value: Option[int32]

fn main() -> None:
    let meters: any[Meter] = any(Meter())
    meters.value += 1
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert result.stderr == ""


@E2E_SKIP
def test_native_compiler_writes_nested_class_fields_through_junctions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Inner:
    pub value: int32 = 0

class Box:
    pub inner: Inner = Inner()

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    boxes.inner.value := 7
    print(boxes.inner.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_writes_fields_through_nested_junction_receivers(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

fn main() -> None:
    let nested: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))
    nested.value := 7
    print(nested.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(7, 7), 7)\n"


@E2E_SKIP
def test_native_compiler_compounds_fields_through_nested_junction_receivers(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

fn amount() -> int32:
    print('rhs')
    return 2

fn main() -> None:
    let nested: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))
    let updated: any[all[int32], int32] = (nested.value += amount())
    print(updated)
    print(nested.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "rhs\nany(all(3, 4), 5)\nany(all(3, 4), 5)\n"


@E2E_SKIP
def test_native_compiler_writes_through_multiple_junction_levels(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

fn main() -> None:
    let nested: any[all[any[Counter]], Counter] = any(all(any(Counter(1), Counter(2))), Counter(3))
    nested.value := 7
    print(nested.value)
    print(nested.value += 1)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(7, 7)), 7)\nany(all(any(8, 8)), 8)\n"


@E2E_SKIP
def test_native_compiler_writes_owned_fields_through_nested_junctions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Inner:
    pub name: string = 'old'

fn next_name() -> string:
    print('rhs')
    return 'new'

fn main() -> None:
    let nested: any[all[Inner]] = any(all(Inner(), Inner()))
    nested.name := next_name()
    print(nested.name)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "rhs\nany(all('new', 'new'))\n"


@E2E_SKIP
def test_native_compiler_writes_nested_class_field_through_protocol_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Inner:
    pub value: int32 = 0

protocol HasInner:
    inner: Inner

class Box:
    pub inner: Inner = Inner()

fn main() -> None:
    let boxes: any[HasInner] = any(Box(), Box())
    boxes.inner.value := 7
    boxes.inner.value += 2
    print(boxes.inner.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(9, 9)\n"


@E2E_SKIP
def test_native_compiler_writes_nested_field_through_specialized_protocol_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Inner:
    pub value: int32 = 0

protocol HasInner:
    type Item
    inner: Item

class Box:
    pub inner: Inner = Inner()

fn main() -> None:
    let boxes: any[HasInner[Item=Inner]] = any(Box(), Box())
    boxes.inner.value := 7
    print(boxes.inner.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_writes_nested_protocol_field_inside_class_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    value: int32

class Inner:
    pub value: int32 = 0

class Box:
    pub inner: HasValue

    fn new(inner: HasValue) -> Box:
        self.inner = inner
        return self

fn main() -> None:
    let boxes: any[Box] = any(Box(Inner()), Box(Inner()))
    boxes.inner.value := 7
    print(boxes.inner.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_writes_specialized_protocol_field_inside_class_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    type Item
    value: Item

class Inner:
    pub value: int32 = 0

class Box:
    pub inner: HasValue[Item=int32]

    fn new(inner: HasValue[Item=int32]) -> Box:
        self.inner = inner
        return self

fn main() -> None:
    let boxes: any[Box] = any(Box(Inner()), Box(Inner()))
    boxes.inner.value := 7
    print(boxes.inner.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_writes_nested_fields_to_projected_temporary_only(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Inner:
    pub value: int32 = 0

class Box:
    pub inner: Inner = Inner()

fn view(boxes: any[Box]) -> any[Box]:
    print('view')
    return boxes

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    view(boxes).inner.value := 7
    print(boxes.inner.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "view\nany(0, 0)\n"


@E2E_SKIP
def test_native_compiler_keeps_projected_junction_field_writes_isolated(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Inner:
    pub value: int32 = 0

class Box:
    pub inner: Inner = Inner()

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    let projected: any[Inner] = boxes.inner
    projected.value := 7
    print(projected.value)
    print(boxes.inner.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\nany(0, 0)\n"


@E2E_SKIP
def test_native_compiler_writes_owned_nested_fields_once(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Inner:
    pub name: string = 'old'

class Box:
    pub inner: Inner = Inner()

fn next_name() -> string:
    print('rhs')
    return 'new'

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    boxes.inner.name := next_name()
    print(boxes.inner.name)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "rhs\nany('new', 'new')\n"


@E2E_SKIP
def test_native_compiler_rejects_nested_junction_write_to_constant_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Inner:
    pub const value: int32 = 0

class Box:
    pub inner: Inner = Inner()

fn main() -> None:
    let boxes: any[Box] = any(Box())
    boxes.inner.value := 7
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Cannot assign to constant member 'value'" in result.stderr


@E2E_SKIP
def test_native_compiler_reads_chained_fields_from_protocol_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Inner:
    pub value: int32 = 5

    pub fn current(self) -> int32:
        return self.value

protocol HasInner:
    inner: Inner

class Box:
    pub inner: Inner = Inner()

fn main() -> None:
    let values: any[HasInner] = any(Box(), Box())
    print(values.inner.value)
    print(values.inner.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(5, 5)\nany(5, 5)\n"


@E2E_SKIP
def test_native_compiler_projects_nested_junction_from_protocol_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Leaf:
    pub value: int32 = 7

protocol HasItems:
    items: any[Leaf]

class Box:
    pub items: any[Leaf] = any(Leaf(), Leaf())

fn main() -> None:
    let boxes: any[HasItems] = any(Box())
    print(boxes.items.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(any(7, 7))\n"
    ir_text = (tmp_path / "build" / "program.ll").read_text()
    callback_start = ir_text.index("define void @.sigil.junction.protocol.field.")
    callback_end = ir_text.index("\n}", callback_start)
    assert ".sigil.typeops.any[int32].retain" not in ir_text[callback_start:callback_end]


@E2E_SKIP
def test_native_compiler_releases_junction_write_result_after_len(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Item:
    name: string = ''

fn make_name() -> string:
    return `name`

fn main() -> None:
    let items: any[Item] = any(Item())
    print(len(items.name := make_name()))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "4\n"


@E2E_SKIP
def test_native_compiler_writes_through_temporary_junction_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    pub value: int32 = 0

fn view(values: any[Box]) -> any[Box]:
    print('view')
    return values

fn main() -> None:
    let box: Box = Box()
    let values: any[Box] = any(box)
    view(values).value := 7
    print(values.value)
    print(box.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "view\nany(7)\n0\n"


@E2E_SKIP
def test_native_compiler_uses_temporary_junction_write_as_expression(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    pub value: int32 = 0

fn view(values: any[Box]) -> any[Box]:
    return values

fn main() -> None:
    let values: any[Box] = any(Box())
    print(view(values).value := 7)
    print(values.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\nany(7)\n"


@E2E_SKIP
def test_native_compiler_snapshots_temporary_receiver_before_rhs_reassignment(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    pub value: int32 = 0

let values: any[Box] = any(Box())

fn view(current: any[Box]) -> any[Box]:
    print('view')
    return current

fn replace() -> int32:
    print('replace')
    values := any(Box())
    return 7

fn main() -> None:
    let old: any[Box] = values
    view(values).value := replace()
    print(old.value)
    print(values.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "view\nreplace\nany(7)\nany(0)\n"


@E2E_SKIP
def test_native_compiler_rejects_receiver_dependent_junction_method_defaults(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class First:
    value: int32 = 0

    fn new(value: int32):
        self.value := value

    pub fn read(self, amount: int32 = self.value) -> int32:
        return amount

class Second:
    value: int32 = 0

    fn new(value: int32):
        self.value := value

    pub fn read(self, amount: int32 = self.value) -> int32:
        return amount

fn main() -> None:
    let values: any[First, Second] = any(First(1), Second(2))
    print(values.read())
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Junction methods cannot use receiver-dependent defaults" in result.stderr


@E2E_SKIP
def test_native_compiler_contextualizes_none_write_across_different_option_fields(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class NumberBox:
    extra: Option[int32] = 1

    pub fn empty(self) -> bool:
        let absent: Option[int32] = None
        return self.extra == absent

class TextBox:
    extra: Option[string] = 'original'

    pub fn empty(self) -> bool:
        let absent: Option[string] = None
        return self.extra == absent

fn main() -> None:
    let boxes: any[NumberBox, TextBox] = any(NumberBox(), TextBox())
    let saved: Option[int32] = (boxes.extra := None)
    let absent: Option[int32] = None
    print(saved == absent)
    print(boxes.empty())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\nany(true, true)\n"


@E2E_SKIP
def test_native_compiler_releases_owned_member_when_constructing_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Item:
    name: string = ''

fn make_name() -> string:
    return `name`

fn main() -> None:
    let items: any[Item] = any(Item())
    let names: any[string] = any(items.name := make_name())
    print(names)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any('name')\n"


@E2E_SKIP
def test_native_compiler_binds_named_arguments_per_junction_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class First:
    pub fn combine(self, a: int32, b: int32) -> int32:
        return a * 10 + b

class Second:
    pub fn combine(self, b: int32, a: int32) -> int32:
        return a * 10 + b

fn main() -> None:
    let values: any[First, Second] = any(First(), Second())
    print(values.combine(a=1, b=2))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(12, 12)\n"


@E2E_SKIP
def test_native_compiler_returns_from_main_inside_junction_loop(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1)
    for value in values:
        return None
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr


@E2E_SKIP
def test_native_compiler_assigns_payload_to_junction_option_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class IntBox:
    extra: Option[int32]

    pub fn matches(self) -> bool:
        let expected: Option[int32] = 42
        return self.extra == expected

class FloatBox:
    extra: Option[float64]

    pub fn matches(self) -> bool:
        let expected: Option[float64] = 42
        return self.extra == expected

class WideBox:
    extra: Option[int64]

    pub fn matches(self) -> bool:
        let expected: Option[int64] = 42
        return self.extra == expected

class NestedBox:
    extra: Option[Option[int32]]

    pub fn matches(self) -> bool:
        let expected: Option[Option[int32]] = 42
        return self.extra == expected

fn main() -> None:
    let boxes: any[IntBox, FloatBox, WideBox, NestedBox] = any(IntBox(), FloatBox(), WideBox(), NestedBox())
    boxes.extra := 42
    print(boxes.matches())
    let wide: any[WideBox] = any(WideBox())
    let source: Option[int32] = 42
    wide.extra := source
    print(wide.matches())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, true, true, true)\nany(true)\n"


@E2E_SKIP
def test_native_compiler_distributes_values_to_option_parameters(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Checker:
    pub fn valid(self, value: Option[int32]) -> bool:
        let expected: Option[int32] = 2
        return value == expected

fn valid(value: Option[int32]) -> bool:
    let expected: Option[int32] = 1
    return value == expected

fn main() -> None:
    let values: any[int32] = any(1, 2)
    let checks: any[bool] = valid(values)
    let checkers: any[Checker] = any(Checker())
    let method_checks: any[bool] = checkers.valid(values)
    print(checks)
    print(method_checks)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false)\nany(false, true)\n"


@E2E_SKIP
def test_native_compiler_rejects_parameter_dependent_default_in_distributed_function(
    tmp_path: Path,
) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32 = left + 1) -> int32:
    return left + right

fn main() -> None:
    let values: any[int32] = add(any(1, 2))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Distributed calls cannot use parameter-dependent defaults" in result.stderr


@E2E_SKIP
def test_native_compiler_rejects_parameter_dependent_default_in_junction_method(
    tmp_path: Path,
) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn add(self, left: int32, right: int32 = left + 1) -> int32:
        return left + right

fn main() -> None:
    let counters: any[Counter] = any(Counter(), Counter())
    let values: any[int32] = counters.add(1)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Junction methods cannot use parameter-dependent defaults" in result.stderr


@E2E_SKIP
def test_native_compiler_distributes_junction_argument_to_scalar_receiver_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1

fn main() -> None:
    let counter: Counter = Counter()
    let values: any[int32] = counter.add(any(1, 2))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2, 3)\n"


@E2E_SKIP
def test_native_compiler_specializes_generic_method_for_every_junction_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let calls: int32 = 0

class First:
    pub fn echo[T](self, value: T) -> T:
        calls := calls * 10 + 1
        return value

class Second:
    pub fn echo[T](self, value: T) -> T:
        calls := calls * 10 + 2
        return value

fn main() -> None:
    let values: any[First, Second] = any(First(), Second())
    let echoes: any[int32] = values.echo[int32](7)
    print(echoes)
    print(calls)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n12\n"


@E2E_SKIP
def test_native_compiler_distributes_method_call_on_captured_scalar_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn add(self, amount: int32) -> int32:
        return self.value + amount

fn main() -> None:
    let counter: Counter = Counter(10)
    fn run() -> any[int32]:
        return counter.add(any(1, 2))
    print(run())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 12)\n"


@E2E_SKIP
def test_native_compiler_preserves_earlier_junction_argument_when_later_argument_reassigns_it(
    tmp_path: Path,
) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32) -> int32:
    return left + right

fn main() -> None:
    let values: any[int32] = any(1, 2)
    let results: any[int32] = add(values, (values := any(3))[0])
    print(results)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(4, 5)\n"


@E2E_SKIP
def test_native_compiler_snapshots_binary_left_operand_before_right_operand(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2)
    let sums: any[int32] = values + (values := any(10))
    print(sums)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 12)\n"


@E2E_SKIP
def test_native_compiler_snapshots_junction_members_before_later_reassignment(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let source: string = `old`
    let values: any[string] = any(source, (source := `new`))
    print(values)
    print(source)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any('old', 'new')\nnew\n"


@E2E_SKIP
def test_native_compiler_snapshots_method_receiver_before_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self, replacements: any[Counter]) -> int32:
        return self.value

fn main() -> None:
    let counters: any[Counter] = any(Counter(1), Counter(2))
    let values: any[int32] = counters.current((counters := any(Counter(10), Counter(20))))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_snapshots_junction_before_evaluating_index(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let values: any[int32] = any(1, 2)

fn replace_values() -> int32:
    values := any(3)
    return 0

fn main() -> None:
    print(values[(replace_values())])
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\nany(3)\n"


@E2E_SKIP
def test_native_compiler_reads_and_writes_global_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: int32 = 0

    fn new(value: int32) -> Box:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

let boxes: any[Box] = any(Box(1), Box(2))

fn main() -> None:
    boxes.value := 7
    print(boxes.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_narrows_global_junction_in_if_branch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let values: any[int32] = any(1, -2, 3)

fn main() -> None:
    if values > 0:
        print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 3)\n"


@E2E_SKIP
def test_native_compiler_uses_captured_junction_receiver_over_global_name(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class GlobalCounter:
    value: int32 = 0

    fn new(value: int32) -> GlobalCounter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

let counters: any[GlobalCounter] = any(GlobalCounter(90))

fn main() -> None:
    let counters: any[Counter] = any(Counter(1), Counter(2))
    fn current_values() -> any[int32]:
        return counters.current()
    print(current_values())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_dispatches_and_writes_global_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

let counters: any[Counter] = any(Counter(1), Counter(2))

fn main() -> None:
    counters.value := 7
    print(counters.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_writes_junction_field_through_capture_with_global_shadow(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class GlobalBox:
    pub value: int32 = 0

    fn new(value: int32) -> GlobalBox:
        self.value := value
        return self

class Box:
    pub value: int32 = 0

    fn new(value: int32) -> Box:
        self.value := value
        return self

let boxes: any[GlobalBox] = any(GlobalBox(90))

fn main() -> None:
    let boxes: any[Box] = any(Box(1), Box(2))
    fn update() -> None:
        boxes.value := 7
        return None

    update()
    print(boxes.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_writes_junction_field_through_capture_without_global(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    pub value: int32 = 0

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    fn update() -> None:
        boxes.value := 7
        return None

    update()
    print(boxes.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_reads_and_writes_imported_global_junction(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        """export class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

export let counters: any[Counter] = any(Counter(1), Counter(2))
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """from state import counters

fn main() -> None:
    counters.value := 7
    print(counters.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_specializes_imported_generic_junction_members(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        """export class Box[T]:
    pub value: T

    fn new(value: T) -> Box[T]:
        self.value = value
        return self

    pub fn current(self) -> T:
        return self.value

export let integer_boxes: any[Box[int32]] = any(Box[int32](1), Box[int32](2))
export let string_boxes: any[Box[string]] = any(Box[string]('old'), Box[string]('old'))
""",
        encoding="utf-8",
    )
    source = """from state import integer_boxes, string_boxes

fn main() -> None:
    integer_boxes.value := 7
    string_boxes.value := `new`
    print(integer_boxes.current())
    print(string_boxes.current())
"""
    result = run_program(tmp_path, source, capture_native_output=True)

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\nany('new', 'new')\n"


@E2E_SKIP
def test_native_compiler_specializes_generic_methods_for_imported_junction_members(tmp_path: Path) -> None:
    (tmp_path / "items.sl").write_text(
        """export class First:
    pub fn echo[T](self, value: T) -> T:
        return value

export class Second:
    pub fn echo[T](self, value: T) -> T:
        return value

export let values: any[First, Second] = any(First(), Second())
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """from items import values

fn main() -> None:
    let echoes: any[int32] = values.echo[int32](7)
    print(echoes)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_specializes_imported_junction_methods_for_every_member(tmp_path: Path) -> None:
    (tmp_path / "items.sl").write_text(
        """export class First:
    pub fn echo[T](self, value: T) -> T:
        return value

export class Second:
    pub fn echo[T](self, value: T) -> T:
        return value

export let values: any[First, Second] = any(First(), Second())
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """from items import values

fn main() -> None:
    let echoes: any[int32] = values.echo[int32](7)
    print(echoes)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_resolves_captured_global_junction_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

let counters: any[Counter] = any(Counter(90))

fn main() -> None:
    let counters: any[Counter] = any(Counter(1), Counter(2))
    fn current_values() -> any[int32]:
        return counters.current()
    print(current_values())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_narrows_source_junction_before_rhs_reassigns_it(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let values: any[int32] = any(1, 2)

fn replace_values() -> int32:
    values := any(10)
    return 0

fn main() -> None:
    if values > replace_values():
        print(values)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany(10)\n"


@E2E_SKIP
def test_native_compiler_calls_methods_on_nested_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

fn main() -> None:
    let nested: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))
    print(nested.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(1, 2), 3)\n"


@E2E_SKIP
def test_native_compiler_evaluates_nested_method_argument_once(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn add(self, amount: int32) -> int32:
        return self.value + amount

fn amount() -> int32:
    print('arg')
    return 10

fn main() -> None:
    let nested: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))
    let result: any[all[int32], int32] = nested.add(amount())
    print(result)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "arg\nany(all(11, 12), 13)\n"


@E2E_SKIP
def test_native_compiler_calls_nested_methods_with_named_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn combine(self, left: int32, right: int32) -> int32:
        return self.value + left * 10 + right

fn left() -> int32:
    print('left')
    return 4

fn right() -> int32:
    print('right')
    return 5

fn main() -> None:
    let nested: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))
    print(nested.combine(right=right(), left=left()))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "right\nleft\nany(all(46, 47), 48)\n"


@E2E_SKIP
def test_native_compiler_binds_named_arguments_for_each_nested_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class First:
    pub fn combine(self, left: int32, right: int32) -> int32:
        return left * 10 + right

class Second:
    pub fn combine(self, right: int32, left: int32) -> int32:
        return left * 10 + right

fn main() -> None:
    let nested: any[all[First, Second], First] = any(all(First(), Second()), First())
    print(nested.combine(right=2, left=1))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(12, 12), 12)\n"


@E2E_SKIP
def test_native_compiler_binds_distributed_named_arguments_for_nested_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class First:
    pub fn combine(self, left: int32, right: int32) -> int32:
        return left * 10 + right

class Second:
    pub fn combine(self, right: int32, left: int32) -> int32:
        return left * 10 + right

fn main() -> None:
    let nested: any[all[First, Second]] = any(all(First(), Second()))
    print(nested.combine(right=any(2, 3), left=any(1, 4)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(12, 12), all(42, 42), all(13, 13), all(43, 43))\n"


@E2E_SKIP
def test_native_compiler_binds_nested_defaults_by_parameter_name(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class First:
    pub fn combine(self, left: int32 = 1, right: int32 = 5) -> int32:
        return left * 10 + right

class Second:
    pub fn combine(self, right: int32 = 5, left: int32 = 1) -> int32:
        return left * 10 + right

fn main() -> None:
    let nested: any[all[First, Second]] = any(all(First(), Second()))
    print(nested.combine(left=2))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(25, 25))\n"


@E2E_SKIP
def test_native_compiler_specializes_generic_methods_for_all_nested_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class First:
    pub fn echo[T](self, value: T) -> T:
        return value

class Second:
    pub fn echo[T](self, value: T) -> T:
        return value

fn main() -> None:
    let nested: any[all[First, Second], First] = any(all(First(), Second()), First())
    print(nested.echo[int32](7))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(7, 7), 7)\n"


@E2E_SKIP
def test_native_compiler_specializes_imported_generic_methods_for_nested_members(tmp_path: Path) -> None:
    (tmp_path / "items.sl").write_text(
        """export class First:
    pub fn echo[T](self, value: T) -> T:
        return value

export class Second:
    pub fn echo[T](self, value: T) -> T:
        return value

export let nested: any[all[First, Second]] = any(all(First(), Second()))
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """from items import nested

fn main() -> None:
    print(nested.echo[int32](7))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(7, 7))\n"


@E2E_SKIP
def test_native_compiler_calls_methods_through_multiple_nested_levels(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

fn main() -> None:
    let nested: any[all[any[Counter]], Counter] = any(all(any(Counter(1), Counter(2))), Counter(3))
    print(nested.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 2)), 3)\n"


@E2E_SKIP
def test_native_compiler_dispatches_through_retyped_nested_variable(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

fn main() -> None:
    let inner: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
    let outer: any[all[any[Counter]]] = any(inner)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_dispatches_through_narrowed_junction_alias(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

fn main() -> None:
    let inner: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
    let narrowed: all[any[Counter]] = inner
    let outer: any[all[any[Counter]]] = any(narrowed)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_dispatches_through_narrowed_junction_parameter(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

fn wrap(value: all[any[Counter]]) -> any[all[any[Counter]]]:
    return any(value)

fn main() -> None:
    let inner: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
    print(wrap(inner).current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_dispatches_through_narrowed_junction_return(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

fn narrow() -> all[any[Counter]]:
    let inner: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
    return inner

fn main() -> None:
    let outer: any[all[any[Counter]]] = any(narrow())
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_dispatches_through_narrowed_junction_assignment(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

fn main() -> None:
    let wide: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
    let narrow: all[any[Counter]] = all(any(Counter()))
    narrow := wide
    let outer: any[all[any[Counter]]] = any(narrow)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_widens_numeric_members_in_nested_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let narrow: all[int8] = all(int8(-2), int8(3))
    let widened: any[all[int32]] = any(narrow)
    print(widened + int32(1))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(-1, 4))\n"


@E2E_SKIP
def test_native_compiler_widens_tuple_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn is_first(pair: tuple[int64, int32]) -> bool:
    return match pair:
        (number, other) if number == int64(2) => other == int32(5)
        _ => false

fn make() -> all[tuple[int64, int32]]:
    let first: tuple[int32, int32] = (int32(2), int32(5))
    let second: tuple[int32, int32] = (int32(3), int32(6))
    let narrow: all[tuple[int32, int32]] = all(first, second)
    return narrow

fn main() -> None:
    let widened: all[tuple[int64, int32]] = make()
    print(is_first(widened))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "all(true, false)\n"


@E2E_SKIP
def test_native_compiler_compares_tuple_members_structurally(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let left: all[tuple[int32, string]] = all((2, 'one'), (3, 'two'))
    let right: all[tuple[int32, string]] = all((2, 'one'), (4, 'four'))
    print(left == right)
    print(left != right)
    let nested: any[all[tuple[int32, string]]] = any(left)
    print(nested == nested)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "all(true, false, false, false)\nall(false, true, true, true)\n"
        "any(all(true, false, false, true))\n"
    )


@E2E_SKIP
def test_native_compiler_prints_tuple_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[tuple[int32, string]] = any((1, 'x'), (2, 'y'))
    print(values)
    let nested: any[all[tuple[int32, string]]] = any(all((1, 'x'), (2, 'y')))
    print(nested)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any([1, 'x'], [2, 'y'])\nany(all([1, 'x'], [2, 'y']))\n"


@E2E_SKIP
def test_native_compiler_prints_and_compares_complex_tuple_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let first: tuple[complex, float64] = (complex(1.0, 2.0), float64(3.5))
    let second: tuple[complex, float64] = (complex(4.0, 0.0), float64(7.5))
    let values: any[tuple[complex, float64]] = any(first, second)
    print(values)
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any([1+2i, 3.5], [4+0i, 7.5])\nany(true, false, false, true)\n"


@E2E_SKIP
def test_native_compiler_widens_nested_tuple_member_to_complex(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make() -> any[all[tuple[complex, string]]]:
    let member: tuple[int32, string] = (int32(2), 'one')
    let inner: all[tuple[int32, string]] = all(member)
    return any(inner)

fn main() -> None:
    let values: any[all[tuple[complex, string]]] = make()
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all([2+0i, 'one']))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_tuple_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn make() -> any[all[tuple[Base, int64]]]:
    let first: tuple[Derived, int32] = (Derived(), int32(1))
    let second: tuple[Derived, int32] = (Derived(), int32(2))
    let inner: all[tuple[Derived, int32]] = all(first, second)
    return any(inner)

fn main() -> None:
    let values: any[all[tuple[Base, int64]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_tuple_generic_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

class Child[U](Base[U]):
    fn new(stored: U):
        super(stored)

fn make() -> any[all[tuple[Base[int32], int64]]]:
    let first: tuple[Child[int32], int32] = (Child[int32](7), int32(1))
    let second: tuple[Child[int32], int32] = (Child[int32](8), int32(2))
    let inner: all[tuple[Child[int32], int32]] = all(first, second)
    return any(inner)

fn main() -> None:
    let values: any[all[tuple[Base[int32], int64]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nongeneric_child_to_generic_base(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

class Child(Base[int32]):
    fn new(stored: int32):
        super(stored)

fn main() -> None:
    let narrow: all[Child] = all(Child(7))
    let widened: any[all[Base[int32]]] = any(narrow)
    print(widened == widened)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true))\n"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            """let item: tuple[Child, int32] = (Child(7), int32(1))
    let narrow: all[tuple[Child, int32]] = all(item)
    let widened: any[all[tuple[Base[int32], int32]]] = any(narrow)
""",
            "any(all(true))\n",
        ),
        (
            """let ok: Result[Child, int32] = Ok(Child(7))
    let err: Result[Child, int32] = Err(int32(1))
    let narrow: all[Result[Child, int32]] = all(ok, err)
    let widened: any[all[Result[Base[int32], int32]]] = any(narrow)
""",
            "any(all(true, false, false, true))\n",
        ),
    ],
)
@E2E_SKIP
def test_native_compiler_retypes_nongeneric_child_inside_tuple_and_result(
    tmp_path: Path, body: str, expected: str
) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

class Child(Base[int32]):
    fn new(stored: int32):
        super(stored)

fn main() -> None:
    """
        + body
        + "    print(widened == widened)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == expected


@E2E_SKIP
def test_native_compiler_widens_nested_tuple_option_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let some: Option[int32] = int32(2)
    let absent: Option[int32] = None
    let first: tuple[Option[int32], string] = (some, 'x')
    let second: tuple[Option[int32], string] = (absent, 'y')
    let narrow: all[tuple[Option[int32], string]] = all(first, second)
    let widened: any[all[tuple[Option[int64], string]]] = any(narrow)
    let expected_some: Option[int64] = int64(2)
    let expected_absent: Option[int64] = None
    let expected_first: tuple[Option[int64], string] = (expected_some, 'x')
    let expected_second: tuple[Option[int64], string] = (expected_absent, 'y')
    let reference: all[tuple[Option[int64], string]] = all(expected_first, expected_second)
    let other: any[all[tuple[Option[int64], string]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_tuple_option_to_complex(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let some: Option[int32] = int32(2)
    let absent: Option[int32] = None
    let first: tuple[Option[int32], int32] = (some, int32(1))
    let second: tuple[Option[int32], int32] = (absent, int32(2))
    let narrow: all[tuple[Option[int32], int32]] = all(first, second)
    let widened: any[all[tuple[Option[complex], int32]]] = any(narrow)
    let expected_some: Option[complex] = complex(2.0, 0.0)
    let expected_absent: Option[complex] = None
    let expected_first: tuple[Option[complex], int32] = (expected_some, int32(1))
    let expected_second: tuple[Option[complex], int32] = (expected_absent, int32(2))
    let reference: all[tuple[Option[complex], int32]] = all(expected_first, expected_second)
    let other: any[all[tuple[Option[complex], int32]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="LeakSanitizer requires Linux")
@pytest.mark.parametrize(
    ("source", "expected_output"),
    [
        (
            """fn main() -> None:
    let some: Option[int32] = int32(2)
    let first: tuple[Option[int32], string] = (some, 'x')
    let narrow: all[tuple[Option[int32], string]] = all(first)
    let widened: any[all[tuple[Option[complex], string]]] = any(narrow)
    let expected_some: Option[complex] = complex(2.0, 0.0)
    let label: string = 'x'
    let expected: tuple[Option[complex], string] = (expected_some, label)
    let reference: all[tuple[Option[complex], string]] = all(expected)
    let other: any[all[tuple[Option[complex], string]]] = any(reference)
    print(widened == other)
""",
            "any(all(true))\n",
        ),
        (
            """let option: Option[complex] = complex(2.0, 0.0)
let label: string = 'x'
let expected: tuple[Option[complex], string] = (option, label)

fn main() -> None:
    expected := (None, 'y')
    label := 'z'
    print(true)
""",
            "true\n",
        ),
        (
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
            "any(all(true, false, false, true))\n",
        ),
        pytest.param(
            """fn increment(value: int32) -> int32:
    return value + 1

fn double(value: int32) -> int32:
    return value * 2

let actions: any[Callable[int32, int32]] = any(increment)

fn replace() -> int32:
    actions := any(double)
    return 5

fn main() -> None:
    print(actions(replace()))
    print(actions(5))
""",
            "any(6)\nany(10)\n",
            id="callable-receiver-replaced",
        ),
        pytest.param(
            """class Box:
    pub value: int32 = 0

fn main() -> None:
    let counters: any[Box] = any(Box())
    counters.value += 1
    print(counters.value)
""",
            "any(1)\n",
            id="discarded-compound-field-write",
        ),
        pytest.param(
            """class Box:
    pub value: int32 = 0

let counters: any[Box] = any(Box())
counters.value += 1

fn main() -> None:
    print(counters.value)
""",
            "any(1)\n",
            id="discarded-module-compound-field-write",
        ),
        pytest.param(
            """fn main() -> None:
    let original: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    let copied: tuple[complex, string] = original
    print(true)
""",
            "true\n",
            id="borrowed-tuple-complex-string-copy",
        ),
        pytest.param(
            """fn identity(value: tuple[complex, string]) -> tuple[complex, string]:
    return value

fn main() -> None:
    let original: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    let returned: tuple[complex, string] = identity(original)
    print(true)
""",
            "true\n",
            id="borrowed-tuple-complex-string-return",
        ),
        pytest.param(
            """fn main() -> None:
    let original: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    print(true)
""",
            "true\n",
            id="literal-tuple-complex-string",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn main() -> None:
    let values: any[tuple[complex, string]] = any(make_pair())
    print(values)
""",
            "any([1+0i, 'one'])\n",
            id="junction-consumes-owned-tuple-temporary",
        ),
        pytest.param(
            """fn main() -> None:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    let values: any[tuple[complex, string]] = any(pair)
    print(values)
""",
            "any([1+0i, 'one'])\n",
            id="junction-borrows-tuple-with-complex",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn take(pair: tuple[complex, string], amount: int32) -> int32:
    return amount

fn main() -> None:
    print(take(make_pair(), any(1, 2)))
""",
            "any(1, 2)\n",
            id="distributed-call-consumes-owned-tuple",
        ),
        pytest.param(
            """class Worker:
    pub fn take(self, pair: tuple[complex, string], amount: int32) -> int32:
        return amount

fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn main() -> None:
    let workers: any[Worker] = any(Worker())
    print(workers.take(make_pair(), 1))
""",
            "any(1)\n",
            id="distributed-method-consumes-owned-tuple",
        ),
        pytest.param(
            """fn take(pair: tuple[complex, string], amount: int32) -> int32:
    return amount

fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn main() -> None:
    let actions = any(take)
    print(actions(make_pair(), 1))
""",
            "any(1)\n",
            id="callable-junction-consumes-owned-tuple",
        ),
        pytest.param(
            """class Box:
    pub value: int32 = 1

let boxes: any[Box] = any(Box())
let projected: any[int32] = boxes.value

fn main() -> None:
    projected := any(2)
    print(projected)
""",
            "any(2)\n",
            id="global-junction-projection-reassignment",
        ),
        pytest.param(
            """class Box:
    pub value: int32 = 1

fn take(values: any[int32]) -> None:
    print(values)
    return None

fn main() -> None:
    let boxes: any[Box] = any(Box())
    take(boxes.value)
""",
            "any(1)\n",
            id="call-consumes-owned-junction-projection",
        ),
        pytest.param(
            """protocol HasValue:
    value: int32

class Box:
    pub value: int32 = 1

fn main() -> None:
    let source: HasValue = Box()
    let first: any[HasValue] = any(source)
    let second: any[HasValue] = any(source)
    let values: set[any[HasValue]] = {first}
    print(values.contains(second))
""",
            "true\n",
            id="class-protocol-snapshot-identity",
        ),
        pytest.param(
            """protocol HasValue:
    value: int32

record Box:
    value: int32

fn main() -> None:
    let source: HasValue = Box { value: 1 }
    let first: any[HasValue] = any(source)
    let second: any[HasValue] = any(source)
    let values: set[any[HasValue]] = {first}
    print(values.contains(second))
""",
            "true\n",
            id="record-protocol-snapshot-identity",
        ),
        pytest.param(
            """protocol Adder:
    fn add(self, amount: int32) -> int32

class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1

fn main() -> None:
    let counter: Adder = Counter()
    print(counter.add(any(all(1, 2), all(3, 4))))
""",
            "any(all(2, 3), all(4, 5))\n",
            id="scalar-method-nested-junction-arguments",
        ),
        pytest.param(
            """class Box:
    pub pair: tuple[complex, string]

    fn new(pair: tuple[complex, string]) -> Box:
        self.pair = pair
        return self

fn main() -> None:
    let box: Box = Box((complex(1.0, 0.0), 'one'))
    print(true)
""",
            "true\n",
            id="class-field-complex-tuple-ownership",
        ),
        pytest.param(
            """class Box:
    pub result: Result[complex, string]

    fn new(result: Result[complex, string]) -> Box:
        self.result = result
        return self

fn main() -> None:
    let box: Box = Box(Ok(complex(1.0, 0.0)))
    print(true)
""",
            "true\n",
            id="class-field-complex-result-ownership",
        ),
        pytest.param(
            """class Box:
    pub result: Result[complex, string]

    fn new(result: Result[complex, string]) -> Box:
        self.result = result
        return self

fn main() -> None:
    let box: Box = Box(Err('bad'))
    print(true)
""",
            "true\n",
            id="class-field-complex-result-error-ownership",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn take(value: tuple[tuple[complex, string]]) -> bool:
    return true

fn main() -> None:
    print(take((make_pair(),)))
""",
            "true\n",
            id="aggregate-consumes-owned-nested-complex-tuple",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn take(value: Result[tuple[complex, string], int32]) -> bool:
    return true

fn main() -> None:
    print(take(Ok(make_pair())))
""",
            "true\n",
            id="result-consumes-owned-nested-complex-tuple",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn take(value: tuple[tuple[complex, string], string]) -> bool:
    return true

fn main() -> None:
    print(take((make_pair(), 'tail')))
""",
            "true\n",
            id="aggregate-releases-only-untracked-members",
        ),
        pytest.param(
            """fn wrap(value: int32) -> all[int32]:
    return all(value)

fn main() -> None:
    let operation: Callable[int32, all[int32]] = wrap
    let actions: any[Callable[int32, all[int32]]] = any(operation)
    print(actions(1))
""",
            "any(all(1))\n",
            id="callable-junction-returns-managed-junction",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn main() -> None:
    let outer: tuple[tuple[complex, string]] = (make_pair(),)
    print(true)
""",
            "true\n",
            id="declaration-consumes-owned-nested-complex-tuple",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    return (complex(1.0, 0.0), 'one')

fn main() -> None:
    let pair: tuple[complex, string] = make_pair()
    print(true)
""",
            "true\n",
            id="direct-complex-tuple-return-releases-literal",
        ),
        pytest.param(
            """fn make_result() -> Result[complex, string]:
    return Err('bad')

fn main() -> None:
    let result: Result[complex, string] = make_result()
    print(true)
""",
            "true\n",
            id="direct-complex-result-return-releases-literal",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn take(pair: tuple[complex, string]) -> bool:
    return true

fn main() -> None:
    print(take(make_pair()))
""",
            "true\n",
            id="ordinary-call-consumes-owned-complex-tuple-once",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn main() -> None:
    make_pair()
    print(true)
""",
            "true\n",
            id="discarded-owned-complex-tuple-call-once",
        ),
        pytest.param(
            """fn take(pair: tuple[complex]) -> bool:
    return true

fn main() -> None:
    print(take((complex(1.0, 0.0),)))
""",
            "true\n",
            id="single-complex-tuple-call-releases-copy",
        ),
        pytest.param(
            """fn make_result() -> Result[complex, string]:
    return Err('new')

class Box:
    pub result: Result[complex, string]

    fn new(result: Result[complex, string]) -> Box:
        self.result = result
        return self

fn main() -> None:
    let box: Box = Box(Err('old'))
    box.result := make_result()
    print(true)
""",
            "true\n",
            id="class-field-assignment-owns-complex-result-once",
        ),
        pytest.param(
            """fn main() -> None:
    let value: tuple[complex, string] = (complex(1.0, 0.0), 'a')
    value := (complex(2.0, 0.0), 'b')
    print(true)
""",
            "true\n",
            id="local-reassignment-releases-raw-complex-tuple",
        ),
        pytest.param(
            """class Box:
    pub value: tuple[complex, string] = (complex(1.0, 0.0), 'old')

    fn new(value: tuple[complex, string]) -> Box:
        self.value = value
        return self

fn main() -> None:
    let box: Box = Box((complex(2.0, 0.0), 'new'))
    print(true)
""",
            "true\n",
            id="class-complex-default-releases-raw-literal",
        ),
        pytest.param(
            """class Holder:
    pub values: any[int32] = any(1, 2)

fn main() -> None:
    let holder: Holder = Holder()
    print(holder.values++)
    print(holder.values)
""",
            "any(1, 2)\nany(2, 3)\n",
            id="class-field-postfix-without-extra-alias",
        ),
        pytest.param(
            """class Leaf:
    pub value: int32 = 7

class Inner:
    pub fn get(self) -> Leaf:
        return Leaf()

class Box:
    pub inner: Inner

    fn new(inner: Inner) -> Box:
        self.inner = inner
        return self

fn main() -> None:
    let box: Box = Box(Inner())
    print(box.inner.get().value)
""",
            "7\n",
            id="scalar-chain-releases-temporary-receiver",
        ),
        pytest.param(
            """class Leaf:
    pub value: int32 = 7

class Box:
    pub fn get(self) -> Leaf:
        return Leaf()

fn main() -> None:
    Box().get()
    print(true)
""",
            "true\n",
            id="discarded-scalar-temporary-method-result",
        ),
        pytest.param(
            """class Box:
    pub value: tuple[complex, string]

    fn new(value: tuple[complex, string]) -> Box:
        self.value = value
        return self

fn main() -> None:
    let boxes: any[Box] = any(Box((complex(0.0, 0.0), 'old')))
    boxes.value := (complex(1.0, 0.0), 'new')
    print(true)
""",
            "true\n",
            id="discarded-complex-junction-field-write",
        ),
        pytest.param(
            """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let actions: any[Callable[int32, int32]] = any(increment)
    print(actions[0](5))
""",
            "any(6)\n",
            id="indexed-callable-junction-releases-view",
        ),
        pytest.param(
            """fn increment(value: int32) -> int32:
    return value + 1

protocol HasActions:
    actions: any[Callable[int32, int32]]

class Box:
    pub actions: any[Callable[int32, int32]] = any(increment)

fn main() -> None:
    let box: HasActions = Box()
    print(box.actions[int32(0)](5))
""",
            "any(6)\n",
            id="indexed-protocol-callable-field-releases-view",
        ),
        pytest.param(
            """fn increment(value: int32) -> int32:
    return value + 1

record Box:
    actions: any[Callable[int32, int32]]

fn main() -> None:
    let box = Box { actions: any(increment) }
    print(box.actions[int32(0)](5))
""",
            "any(6)\n",
            id="indexed-record-callable-field-releases-view",
        ),
        pytest.param(
            """fn identity[T](value: T) -> T:
    return value

fn wrap[T](value: T) -> T:
    let result: T = identity(value)
    return result

fn main() -> None:
    print(wrap[complex](complex(1.0, 2.0)))
""",
            "1+2i\n",
            id="generic-complex-result-does-not-leak",
        ),
        pytest.param(
            """class Box[T]:
    pub value: T

    fn new(value: T) -> Box[T]:
        self.value = value
        return self

fn main() -> None:
    let box: Box[int32] = Box[int32](7)
    print(box.value)
""",
            "7\n",
            id="generic-class-local-releases-owner",
        ),
        pytest.param(
            """protocol HasValue:
    value: int32

class Box:
    pub value: int32 = 7

fn main() -> None:
    let box: Box = Box()
    let values: any[HasValue] = any(box)
    print(values.value)
""",
            "any(7)\n",
            id="borrowed-class-to-protocol-junction-retains-once",
        ),
        pytest.param(
            """protocol HasName:
    fn name(self) -> string

class Box:
    pub fn name(self) -> string:
        return 'ok'

fn main() -> None:
    let values: any[HasName] = any(Box())
    print(values.name())
""",
            "any('ok')\n",
            id="protocol-junction-method-releases-owned-result",
        ),
        pytest.param(
            """protocol HasValue:
    fn value(self) -> complex

class Box:
    pub fn value(self) -> complex:
        return complex(1.0, 2.0)

fn main() -> None:
    let values: any[HasValue] = any(Box())
    print(values.value())
""",
            "any(1+2i)\n",
            id="protocol-junction-method-releases-complex-result",
        ),
        pytest.param(
            """protocol HasClone:
    value: int32
    fn clone(self) -> Self

class Box:
    pub value: int32 = 7

    pub fn clone(self) -> Box:
        return self

fn main() -> None:
    let values: any[HasClone] = any(Box())
    print(values.clone().value)
""",
            "any(7)\n",
            id="protocol-junction-method-retains-self-result",
        ),
    ],
)
def test_native_compiler_releases_managed_junction_payloads(
    tmp_path: Path, source: str, expected_output: str
) -> None:
    result = run_program(
        tmp_path,
        source,
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr

    llvm = (tmp_path / "build" / "program.ll").read_text()
    llvm = "\n".join(
        line.rsplit(" {", 1)[0] + " sanitize_address {" if line.startswith("define ") else line
        for line in llvm.splitlines()
    )
    instrumented_ir = tmp_path / "build" / "program_asan.ll"
    instrumented_object = tmp_path / "build" / "program_asan.o"
    available_passes = subprocess.run(["opt", "--print-passes"], capture_output=True, text=True, check=False)
    assert available_passes.returncode == 0, available_passes.stderr
    asan_passes = "asan-module,asan" if "asan-module" in available_passes.stdout else "asan"
    instrument = subprocess.run(
        ["opt", f"-passes={asan_passes}", "-S", "-o", instrumented_ir, "-"],
        input=llvm,
        capture_output=True,
        text=True,
        check=False,
    )
    assert instrument.returncode == 0, instrument.stderr
    assert "__asan_report" in instrumented_ir.read_text()
    lower = subprocess.run(
        ["llc", "-filetype=obj", instrumented_ir, "-o", instrumented_object],
        capture_output=True,
        text=True,
        check=False,
    )
    assert lower.returncode == 0, lower.stderr
    executable = tmp_path / "program_asan"
    build = subprocess.run(
        [
            "cc",
            "-fsanitize=address",
            "-fno-omit-frame-pointer",
            "-g",
            instrumented_object,
            *sorted((ROOT / "src/runtime").glob("*.c")),
            "-no-pie",
            "-o",
            executable,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert build.returncode == 0, build.stderr
    sanitized = subprocess.run(
        [executable],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1"},
    )
    assert sanitized.returncode == 0, sanitized.stderr
    assert sanitized.stdout == expected_output


@E2E_SKIP
def test_native_compiler_distributes_free_call_over_nested_tuple_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn is_first(pair: tuple[int64, int32]) -> bool:
    return match pair:
        (number, other) if number == int64(2) => other == int32(5)
        _ => false

fn main() -> None:
    let nested: any[all[tuple[int64, int32]]] = any(all((int64(2), int32(5)), (int64(3), int32(6))))
    print(is_first(nested))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false))\n"


@E2E_SKIP
def test_native_compiler_distributes_two_free_call_arguments_with_nested_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn combine(left: int32, right: int32) -> int32:
    return left * 10 + right

fn main() -> None:
    let left: any[all[int32], int32] = any(all(1, 2), 3)
    let right: all[int32] = all(4, 5)
    print(combine(left, right))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(14, 24), all(15, 25), 34, 35)\n"


@E2E_SKIP
def test_native_compiler_distributes_nested_second_free_call_argument(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn combine(left: int32, right: int32) -> int32:
    return left * 10 + right

fn main() -> None:
    let left: any[int32] = any(1, 2)
    let right: all[any[int32], int32] = all(any(4, 5), 6)
    print(combine(left, right))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(any(14, 15), 16, any(24, 25), 26)\n"


@E2E_SKIP
def test_native_compiler_releases_nested_tuple_call_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn mark(pair: tuple[int64, string]) -> bool:
    return true

fn main() -> None:
    let first: tuple[int64, string] = (int64(2), 'one')
    let second: tuple[int64, string] = (int64(3), 'two')
    let nested: any[all[tuple[int64, string]]] = any(all(first, second))
    print(mark(nested))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, true))\n"


@E2E_SKIP
def test_native_compiler_distributes_function_returning_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn wrap(value: int32) -> all[int32]:
    return all(value)

fn main() -> None:
    let values: any[int32] = any(1, 2)
    print(wrap(values))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(1), all(2))\n"


@E2E_SKIP
def test_native_compiler_retypes_flat_and_nested_tuple_strings(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make() -> all[tuple[int64, string]]:
    let first: tuple[int32, string] = (int32(2), 'one')
    let second: tuple[int32, string] = (int32(3), 'two')
    let narrow: all[tuple[int32, string]] = all(first, second)
    return narrow

fn nested() -> any[all[tuple[int64, string]]]:
    let member: tuple[int32, string] = (int32(4), 'four')
    let narrow: all[tuple[int32, string]] = all(member)
    return any(narrow)

fn main() -> None:
    let values: all[tuple[int64, string]] = make()
    let outer: any[all[tuple[int64, string]]] = nested()
    print(values)
    print(outer)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "all([2, 'one'], [3, 'two'])\nany(all([4, 'four']))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_numeric_members_to_float_and_complex(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let narrow: all[int8] = all(int8(-2), int8(3))
    let floats: any[all[float64]] = any(narrow)
    print(floats + float64(0.5))
    let complex_values: any[all[complex]] = any(narrow)
    print(complex_values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(-1.5, 3.5))\nany(all(-2+0i, 3+0i))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_option_numeric_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let present: Option[int32] = int32(1)
    let missing: Option[int32] = None
    let narrow: all[Option[int32]] = all(present, missing)
    let widened: any[all[Option[int64]]] = any(narrow)
    let expected: Option[int64] = int64(1)
    let reference: all[Option[int64]] = all(expected, expected)
    let other: any[all[Option[int64]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, true, false, false))\n"


@E2E_SKIP
def test_native_compiler_widens_doubly_nested_option_numeric_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let present: Option[Option[int32]] = int32(2)
    let missing: Option[Option[int32]] = None
    let narrow: all[Option[Option[int32]]] = all(present, missing)
    let widened: any[all[Option[Option[int64]]]] = any(narrow)
    print(widened == widened)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_widens_doubly_nested_option_members_to_complex(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let present: Option[Option[int32]] = int32(2)
    let missing: Option[Option[int32]] = None
    let narrow: all[Option[Option[int32]]] = all(present, missing)
    let widened: any[all[Option[Option[complex]]]] = any(narrow)
    let expected: Option[Option[complex]] = complex(2.0, 0.0)
    let reference: all[Option[Option[complex]]] = all(expected, expected)
    let other: any[all[Option[Option[complex]]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, true, false, false))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_result_numeric_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let ok: Result[int32, int32] = Ok(int32(2))
    let err: Result[int32, int32] = Err(int32(3))
    let narrow: all[Result[int32, int32]] = all(ok, err)
    let widened: any[all[Result[int64, int64]]] = any(narrow)
    let expected_ok: Result[int64, int64] = Ok(int64(2))
    let expected_err: Result[int64, int64] = Err(int64(3))
    let reference: all[Result[int64, int64]] = all(expected_ok, expected_err)
    let other: any[all[Result[int64, int64]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_result_to_complex(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let ok: Result[int32, string] = Ok(int32(2))
    let err: Result[int32, string] = Err('bad')
    let narrow: all[Result[int32, string]] = all(ok, err)
    let widened: any[all[Result[complex, string]]] = any(narrow)
    let expected_ok: Result[complex, string] = Ok(complex(2.0, 0.0))
    let reference: all[Result[complex, string]] = all(expected_ok)
    let other: any[all[Result[complex, string]]] = any(reference)
    print(widened == other)
    print(widened == widened)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false))\nany(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_result_with_unchanged_error(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let ok: Result[int32, string] = Ok(int32(2))
    let err: Result[int32, string] = Err('bad')
    let narrow: all[Result[int32, string]] = all(ok, err)
    let widened: any[all[Result[int64, string]]] = any(narrow)
    let expected_ok: Result[int64, string] = Ok(int64(2))
    let expected_err: Result[int64, string] = Err('bad')
    let reference: all[Result[int64, string]] = all(expected_ok, expected_err)
    let other: any[all[Result[int64, string]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_result_with_unchanged_success(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let ok: Result[string, int32] = Ok('good')
    let err: Result[string, int32] = Err(int32(3))
    let narrow: all[Result[string, int32]] = all(ok, err)
    let widened: any[all[Result[string, int64]]] = any(narrow)
    let expected_ok: Result[string, int64] = Ok('good')
    let expected_err: Result[string, int64] = Err(int64(3))
    let reference: all[Result[string, int64]] = all(expected_ok, expected_err)
    let other: any[all[Result[string, int64]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_result_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn make() -> any[all[Result[Base, int64]]]:
    let ok: Result[Derived, int32] = Ok(Derived())
    let err: Result[Derived, int32] = Err(int32(3))
    let inner: all[Result[Derived, int32]] = all(ok, err)
    return any(inner)

fn main() -> None:
    let values: any[all[Result[Base, int64]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_result_class_to_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn current(self) -> int32

class Counter:
    pub fn current(self) -> int32:
        return 7

fn make() -> any[all[Result[HasValue, int64]]]:
    let ok: Result[Counter, int32] = Ok(Counter())
    let err: Result[Counter, int32] = Err(int32(3))
    let inner: all[Result[Counter, int32]] = all(ok, err)
    return any(inner)

fn main() -> None:
    let values: any[all[Result[HasValue, int64]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_constructs_result_with_absent_protocol_option(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn current(self) -> int32

fn main() -> None:
    let absent: Result[Option[HasValue], int64] = Ok(None)
    print(absent == absent)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_result_option_class_to_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn current(self) -> int32

class Counter:
    pub fn current(self) -> int32:
        return 7

fn make() -> any[all[Result[Option[HasValue], int64]]]:
    let present: Result[Option[Counter], int32] = Ok(Counter())
    let absent: Result[Option[Counter], int32] = Ok(None)
    let failed: Result[Option[Counter], int32] = Err(int32(3))
    let inner: all[Result[Option[Counter], int32]] = all(present, absent, failed)
    return any(inner)

fn main() -> None:
    let values: any[all[Result[Option[HasValue], int64]]] = make()
    let absent: Result[Option[HasValue], int64] = Ok(None)
    let failed: Result[Option[HasValue], int64] = Err(int64(3))
    let reference: all[Result[Option[HasValue], int64]] = all(absent, failed)
    let expected: any[all[Result[Option[HasValue], int64]]] = any(reference)
    print(values == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(false, false, true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_result_double_option_class_to_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn current(self) -> int32

class Counter:
    pub fn current(self) -> int32:
        return 7

fn make() -> any[all[Result[Option[Option[HasValue]], int64]]]:
    let present: Result[Option[Option[Counter]], int32] = Ok(Counter())
    let absent: Result[Option[Option[Counter]], int32] = Ok(None)
    let failed: Result[Option[Option[Counter]], int32] = Err(int32(3))
    let inner: all[Result[Option[Option[Counter]], int32]] = all(present, absent, failed)
    return any(inner)

fn main() -> None:
    let values: any[all[Result[Option[Option[HasValue]], int64]]] = make()
    let absent: Result[Option[Option[HasValue]], int64] = Ok(None)
    let failed: Result[Option[Option[HasValue]], int64] = Err(int64(3))
    let reference: all[Result[Option[Option[HasValue]], int64]] = all(absent, failed)
    let expected: any[all[Result[Option[Option[HasValue]], int64]]] = any(reference)
    print(values == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(false, false, true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_result_option_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn make() -> any[all[Result[Option[Base], int64]]]:
    let present: Result[Option[Derived], int32] = Ok(Derived())
    let absent: Result[Option[Derived], int32] = Ok(None)
    let failed: Result[Option[Derived], int32] = Err(int32(3))
    let inner: all[Result[Option[Derived], int32]] = all(present, absent, failed)
    return any(inner)

fn main() -> None:
    let values: any[all[Result[Option[Base], int64]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, false, true, false, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_result_generic_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

class Child[U](Base[U]):
    fn new(stored: U):
        super(stored)

fn make() -> any[all[Result[Base[int32], int64]]]:
    let ok: Result[Child[int32], int32] = Ok(Child[int32](7))
    let err: Result[Child[int32], int32] = Err(int32(3))
    let inner: all[Result[Child[int32], int32]] = all(ok, err)
    return any(inner)

fn main() -> None:
    let values: any[all[Result[Base[int32], int64]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_result_option_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let some: Result[Option[int32], string] = Ok(int32(2))
    let absent: Result[Option[int32], string] = Ok(None)
    let failed: Result[Option[int32], string] = Err('bad')
    let narrow: all[Result[Option[int32], string]] = all(some, absent, failed)
    let widened: any[all[Result[Option[int64], string]]] = any(narrow)
    let expected_some: Result[Option[int64], string] = Ok(int64(2))
    let expected_absent: Result[Option[int64], string] = Ok(None)
    let expected_failed: Result[Option[int64], string] = Err('bad')
    let reference: all[Result[Option[int64], string]] = all(expected_some, expected_absent, expected_failed)
    let other: any[all[Result[Option[int64], string]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, false, true, false, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_widens_nested_result_option_to_complex(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let some: Result[Option[int32], string] = Ok(int32(2))
    let absent: Result[Option[int32], string] = Ok(None)
    let failed: Result[Option[int32], string] = Err('bad')
    let narrow: all[Result[Option[int32], string]] = all(some, absent, failed)
    let widened: any[all[Result[Option[complex], string]]] = any(narrow)
    let expected_some: Result[Option[complex], string] = Ok(complex(2.0, 0.0))
    let expected_absent: Result[Option[complex], string] = Ok(None)
    let reference: all[Result[Option[complex], string]] = all(expected_some, expected_absent)
    let other: any[all[Result[Option[complex], string]]] = any(reference)
    print(widened == other)
    print(widened == widened)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "any(all(true, false, false, true, false, false))\n"
        "any(all(true, false, false, false, true, false, false, false, true))\n"
    )


@E2E_SKIP
def test_native_compiler_widens_nested_option_members_to_complex(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let present: Option[int32] = int32(2)
    let missing: Option[int32] = None
    let narrow: all[Option[int32]] = all(present, missing)
    let widened: any[all[Option[complex]]] = any(narrow)
    let expected: Option[complex] = complex(2.0, 0.0)
    let reference: all[Option[complex]] = all(expected, expected)
    let other: any[all[Option[complex]]] = any(reference)
    print(widened == other)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, true, false, false))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_option_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn make() -> any[all[Option[Base]]]:
    let present: Option[Derived] = Derived()
    let missing: Option[Derived] = None
    let inner: all[Option[Derived]] = all(present, missing)
    return any(inner)

fn main() -> None:
    let result: any[all[Option[Base]]] = make()
    print(result == result)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_optional_nongeneric_child_to_generic_base(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

class Child(Base[int32]):
    fn new(stored: int32):
        super(stored)

fn main() -> None:
    let present: Option[Child] = Child(7)
    let missing: Option[Child] = None
    let narrow: all[Option[Child]] = all(present, missing)
    let widened: any[all[Option[Base[int32]]]] = any(narrow)
    print(widened == widened)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_converts_direct_option_class_junction_members_to_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn value(self) -> int32

class Box:
    pub fn value(self) -> int32:
        return 42

fn make() -> Option[Box]:
    return Box()

fn main() -> None:
    let present: Option[Box] = Box()
    let missing: Option[Box] = None
    let values: any[Option[HasValue]] = any(present, missing)
    print(values == values)
    let owned: any[Option[HasValue]] = any(make())
    print(owned == owned)
    let nested: Option[Option[Box]] = Box()
    let nested_values: any[Option[Option[HasValue]]] = any(nested)
    print(nested_values == nested_values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false, false, true)\nany(true)\nany(true)\n"


@E2E_SKIP
def test_native_compiler_converts_direct_result_class_junction_members_to_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn value(self) -> int32

class Box:
    pub fn value(self) -> int32:
        return 42

fn make() -> Result[Box, int32]:
    return Ok(Box())

fn read(item: Result[HasValue, int32]) -> int32:
    return match item:
        Ok(value) => value.value()
        Err(error) => error
        _ => 0

fn main() -> None:
    let present: Result[Box, int32] = Ok(Box())
    let missing: Result[Box, int32] = Err(7)
    let values: any[Result[HasValue, int32]] = any(present, missing)
    print(values == values)
    print(read(values))
    let owned: any[Result[HasValue, int32]] = any(make())
    print(owned == owned)
    let optional: Result[Option[Box], int32] = Ok(Box())
    let optional_values: any[Result[Option[HasValue], int32]] = any(optional)
    print(optional_values == optional_values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false, false, true)\nany(42, 7)\nany(true)\nany(true)\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_option_class_to_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn value(self) -> int32

class Box:
    pub fn value(self) -> int32:
        return 42

fn make() -> any[all[Option[HasValue]]]:
    let present: Option[Box] = Box()
    let missing: Option[Box] = None
    let inner: all[Option[Box]] = all(present, missing)
    return any(inner)

fn main() -> None:
    let values: any[all[Option[HasValue]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_doubly_nested_option_class_to_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn value(self) -> int32

class Box:
    pub fn value(self) -> int32:
        return 42

fn make() -> any[all[Option[Option[HasValue]]]]:
    let present: Option[Option[Box]] = Box()
    let missing: Option[Option[Box]] = None
    let inner: all[Option[Option[Box]]] = all(present, missing)
    return any(inner)

fn main() -> None:
    let values: any[all[Option[Option[HasValue]]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_doubly_nested_option_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn make() -> any[all[Option[Option[Base]]]]:
    let present: Option[Option[Derived]] = Derived()
    let missing: Option[Option[Derived]] = None
    let inner: all[Option[Option[Derived]]] = all(present, missing)
    return any(inner)

fn main() -> None:
    let values: any[all[Option[Option[Base]]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn current(self) -> int32:
        return 1

class Derived(Base):
    override pub fn current(self) -> int32:
        return 2

fn main() -> None:
    let inner: all[Derived] = all(Derived())
    let outer: any[all[Base]] = any(inner)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(2))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_generic_subclass_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

    pub fn value() -> int32:
        return 1

class Child[U](Base[U]):
    fn new(stored: U):
        super(stored)

    override pub fn value() -> int32:
        return 42

fn main() -> None:
    let inner: all[Child[int32]] = all(Child[int32](7))
    let outer: any[all[Base[int32]]] = any(inner)
    print(outer.value())
    print(outer == outer)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(42))\nany(all(true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_option_generic_class_upcast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

class Child[U](Base[U]):
    fn new(stored: U):
        super(stored)

fn make() -> any[all[Option[Base[int32]]]]:
    let present: Option[Child[int32]] = Child[int32](7)
    let missing: Option[Child[int32]] = None
    let inner: all[Option[Child[int32]]] = all(present, missing)
    return any(inner)

fn main() -> None:
    let values: any[all[Option[Base[int32]]]] = make()
    print(values == values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(true, false, false, true))\n"


@E2E_SKIP
def test_native_compiler_retypes_imported_nested_generic_subclass(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        """export class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

    pub fn value() -> int32:
        return 1
""",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        """from base import Base

export class Child[U](Base[U]):
    fn new(stored: U):
        super(stored)

    override pub fn value() -> int32:
        return 42
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """from base import Base
from child import Child

fn main() -> None:
    let inner: all[Child[int32]] = all(Child[int32](7))
    let outer: any[all[Base[int32]]] = any(inner)
    print(outer.value())
    print(outer == outer)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(42))\nany(all(true))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_protocol_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn current(self) -> int32

class Counter:
    pub fn current(self) -> int32:
        return 7

fn main() -> None:
    let inner: all[Counter] = all(Counter())
    let outer: any[all[HasValue]] = any(inner)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(7))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_class_field_initializer(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

let wide: all[any[Counter, Counter]] = all(any(Counter(), Counter()))

class Holder:
    pub values: all[any[Counter]] = wide

fn main() -> None:
    let holder: Holder = Holder()
    let outer: any[all[any[Counter]]] = any(holder.values)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_field_in_explicit_constructor(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

let wide: all[any[Counter, Counter]] = all(any(Counter(), Counter()))

class Holder:
    pub values: all[any[Counter]] = wide

    fn new() -> Holder:
        return self

fn main() -> None:
    let holder: Holder = Holder()
    let outer: any[all[any[Counter]]] = any(holder.values)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_retypes_protocol_junction_field_initializer(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn current(self) -> int32

class Counter:
    pub fn current(self) -> int32:
        return 7

let wide: all[any[Counter]] = all(any(Counter()))

class Holder:
    pub values: all[any[HasValue]] = wide

fn main() -> None:
    let holder: Holder = Holder()
    let outer: any[all[any[HasValue]]] = any(holder.values)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(7)))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_record_field_initializer(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

let wide: all[any[Counter, Counter]] = all(any(Counter(), Counter()))

record Holder:
    values: all[any[Counter]] = wide

fn main() -> None:
    let holder: Holder = Holder {}
    let outer: any[all[any[Counter]]] = any(holder.values)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_junction_written_to_class_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

class Holder:
    pub values: all[any[Counter]] = all(any(Counter()))

fn main() -> None:
    let holder: Holder = Holder()
    let wide: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
    holder.values := wide
    let outer: any[all[any[Counter]]] = any(holder.values)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_junction_written_through_protocol_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

protocol HasValues:
    values: all[any[Counter]]

class Holder:
    pub values: all[any[Counter]] = all(any(Counter()))

fn main() -> None:
    let holder: HasValues = Holder()
    let wide: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
    holder.values := wide
    let outer: any[all[any[Counter]]] = any(holder.values)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_junction_written_to_imported_global(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        """export class Counter:
    pub fn current(self) -> int32:
        return 1

export let narrow: all[any[Counter]] = all(any(Counter()))
export let wide: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """import state
from state import Counter

fn main() -> None:
    state.narrow := state.wide
    let outer: any[all[any[Counter]]] = any(state.narrow)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_owns_nested_method_results_and_preserves_empty_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Label:
    value: string = ''

    fn new(value: string) -> Label:
        self.value := value
        return self

    pub fn name(self, suffix: string) -> string:
        print(suffix)
        return self.value

fn main() -> None:
    let nested: any[all[Label], Label] = any(all(Label('one'), Label('two')), Label('three'))
    let labels: any[all[string], string] = nested.name('!')
    print(labels)
    let empty: any[all[Label]] = any(all())
    print(empty.name('?'))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "!\n!\n!\nany(all('one', 'two'), 'three')\nany(all())\n"


@E2E_SKIP
def test_native_compiler_evaluates_nested_method_default_once_for_empty_result(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn default_amount() -> int32:
    print('default')
    return 10

class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn add(self, amount: int32 = default_amount()) -> int32:
        return self.value + amount

fn main() -> None:
    let nested: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))
    print(nested.add())
    let empty: any[all[Counter]] = any(all())
    print(empty.add())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "default\nany(all(11, 12), 13)\ndefault\nany(all())\n"


@E2E_SKIP
def test_native_compiler_distributes_junction_argument_through_nested_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn add(self, amount: int32) -> int32:
        return self.value + amount

fn main() -> None:
    let nested: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))
    print(nested.add(any(10, 20)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(11, 12), all(21, 22), 13, 23)\n"


@E2E_SKIP
def test_native_compiler_preserves_cartesian_order_for_nested_method_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn add(self, left: int32, right: int32) -> int32:
        return self.value + left + right

fn main() -> None:
    let nested: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))
    print(nested.add(any(10, 20), all(100, 200)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "any(all(111, 112), all(211, 212), all(121, 122), all(221, 222), "
        "113, 213, 123, 223)\n"
    )


@E2E_SKIP
def test_native_compiler_rejects_receiver_default_in_distributed_scalar_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    pub fn add(self, amount: int32, offset: int32 = self.value) -> int32:
        return amount + offset

fn main() -> None:
    let counter: Counter = Counter()
    let values: any[int32] = counter.add(any(1, 2))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Distributed method calls cannot use receiver-dependent defaults" in result.stderr


@E2E_SKIP
def test_native_compiler_evaluates_default_once_for_empty_distribution(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn default_value() -> int32:
    print('default')
    return 1

fn use(value: int32, extra: int32 = default_value()) -> int32:
    return value + extra

class Counter:
    pub fn use_default(self, extra: int32 = default_value()) -> int32:
        return extra

fn main() -> None:
    let values: any[int32] = any()
    let function_result: any[int32] = use(values)
    let counters: any[Counter] = any()
    let method_result: any[int32] = counters.use_default()
    print(function_result)
    print(method_result)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "default\ndefault\nany()\nany()\n"


@E2E_SKIP
def test_native_compiler_keeps_assigned_junction_alive_through_iteration(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1)
    for item in (values := any(2)):
        print(item)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2)\nany(2)\n"


@E2E_SKIP
def test_native_compiler_distributes_unary_over_temporary_junction_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    enabled: bool = true

fn main() -> None:
    print(not any(Box()).enabled)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(false)\n"


@E2E_SKIP
def test_native_compiler_distributes_constructor_calls(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

fn main() -> None:
    let counters: any[Counter] = Counter(any(1, 2))
    print(counters.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_distributes_constructor_over_nested_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

fn main() -> None:
    let values: any[all[int32], int32] = any(all(1, 2), 3)
    let counters: any[all[Counter], Counter] = Counter(values)
    print(counters.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(1, 2), 3)\n"


@E2E_SKIP
def test_native_compiler_distributes_calls_through_capturing_closures(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let offset: int32 = 5
    fn add_offset(value: int32) -> int32:
        return value + offset

    let values: any[int32] = add_offset(any(1, 2))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6, 7)\n"


@E2E_SKIP
def test_native_compiler_distributes_capturing_closure_over_nested_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let offset: int32 = 5
    fn add_offset(value: int32) -> int32:
        return value + offset

    let nested: any[all[int32], int32] = any(all(1, 2), 3)
    print(add_offset(nested))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(6, 7), 8)\n"


@E2E_SKIP
def test_native_compiler_distributes_managed_closure_over_nested_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let offset: list[int32] = [5]
    fn add_offset(value: int32) -> int32:
        return value + offset.get(0)

    let nested: any[all[int32], int32] = any(all(1, 2), 3)
    print(add_offset(nested))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(6, 7), 8)\n"


@E2E_SKIP
def test_native_compiler_distributes_generic_local_function_over_nested_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let offset: int32 = 5
    fn show[T](value: T) -> T:
        print(offset)
        return value

    let nested: any[all[int32], int32] = any(all(1, 2), 3)
    print(show[int32](nested))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "5\n5\n5\nany(all(1, 2), 3)\n"
