import re
import signal
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, ROOT, compile_program, run_program


pytestmark = [pytest.mark.e2e]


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
    compiled = compile_program(source, build_dir)
    assert compiled.returncode == 0, compiled.stderr
    executed = subprocess.run(
        [build_dir / "cycle"], cwd=ROOT, capture_output=True, text=True, check=False, timeout=30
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
    callback = re.search(r"^define void @[^\n]*\.sigil\.junction\.protocol\.field\.", ir_text, re.MULTILINE)
    assert callback is not None
    callback_start = callback.start()
    callback_end = ir_text.index("\n}", callback_start)
    assert ".sigil.typeops.any[int32].retain" not in ir_text[callback_start:callback_end]
