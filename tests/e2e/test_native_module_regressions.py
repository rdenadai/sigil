from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_inherits_generic_method_through_aliased_base(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base[T]:\n    pub fn echo(self, value: T) -> T:\n        return value\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base as Parent\nexport class Child(Parent[int32]):\n    marker: int32 = 1\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from child import Child\nfn main() -> None:\n    let child = Child()\n    print(child.echo(42))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_calls_super_in_module_constructor(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base:\n"
        "    pub value: int32 = 0\n"
        "    fn new() -> Base:\n        self.value := 41\n        return self\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base\n"
        "export class Child(Base):\n"
        "    fn new() -> Child:\n        super()\n        return self\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from child import Child\nfn main() -> None:\n    let child = Child()\n    print(child.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "41\n"


def test_native_compiler_resolves_super_through_aliased_imported_base(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base:\n    pub fn value() -> int32:\n        return 1\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base as Parent\n"
        "export class Child(Parent):\n"
        "    override pub fn value() -> int32:\n        return super.value() + 1\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from child import Child\nfn main() -> None:\n    let child = Child()\n    print(child.value())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n"


def test_native_compiler_initializes_imported_record_default_in_owner_context(tmp_path: Path) -> None:
    (tmp_path / "geometry.sl").write_text(
        "const BASE: int32 = 40\nexport record Point:\n    x: int32\n    y: int32 = BASE + 2\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from geometry import Point\nfn main() -> None:\n"
        "    let point = Point { x: 1 }\n"
        "    print(point.x + point.y)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "43\n"


def test_native_compiler_links_mutable_private_global_used_by_imported_record_default(tmp_path: Path) -> None:
    (tmp_path / "geometry.sl").write_text(
        "let BASE: int32 = 40\nexport record Point:\n    x: int32\n    y: int32 = BASE + 2\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from geometry import Point\nfn main() -> None:\n"
        "    let point = Point { x: 1 }\n"
        "    print(point.x + point.y)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "43\n"


def test_native_compiler_lays_out_public_record_with_private_record_field_type(tmp_path: Path) -> None:
    (tmp_path / "model.sl").write_text(
        "record Inner:\n    value: int32 = 42\nexport record Outer:\n    inner: Inner = Inner { value: 42 }\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from model import Outer\nfn main() -> None:\n    let outer = Outer {}\n    print(outer.inner.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_propagates_generic_callee_through_generic_wrapper(tmp_path: Path) -> None:
    (tmp_path / "identity.sl").write_text(
        "export fn identity[T](value: T) -> T:\n    return value\n",
        encoding="utf-8",
    )
    (tmp_path / "wrapper.sl").write_text(
        "from identity import identity\nexport fn wrap[T](value: T) -> T:\n    return identity[T](value)\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from wrapper import wrap\nfn main() -> None:\n    print(wrap[int32](42))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_propagates_generic_function_value_reference(tmp_path: Path) -> None:
    (tmp_path / "identity.sl").write_text(
        "export fn identity[T](value: T) -> T:\n    return value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from identity import identity\nfn main() -> None:\n"
        "    let callback: Callable[int32, int32] = identity[int32]\n"
        "    print(callback(42))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_converts_imported_class_to_local_protocol(tmp_path: Path) -> None:
    (tmp_path / "box.sl").write_text(
        "export class Box:\n    value: int32 = 9\n    pub fn get() -> int32:\n        return self.value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from box import Box\n"
        "protocol HasValue:\n    value: int32\n"
        "fn read(item: HasValue) -> int32:\n    return item.value\n"
        "fn main() -> None:\n    let box: Box = Box()\n    print(read(box))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "9\n"


def test_native_compiler_specializes_imported_generic_class_methods_per_receiver_type(tmp_path: Path) -> None:
    (tmp_path / "boxes.sl").write_text(
        "export class Box[T]:\n"
        "    value: T\n"
        "    fn new(value: T) -> Box[T]:\n        self.value = value\n        return self\n"
        "    pub fn get_as[U](self, unused: U) -> T:\n        return self.value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from boxes import Box\nfn main() -> None:\n"
        "    let integer_box: Box[int32] = Box[int32](42)\n"
        "    let string_box: Box[string] = Box[string]('ok')\n"
        "    let integer_value: int32 = integer_box.get_as[bool](true)\n"
        "    let string_value: string = string_box.get_as[bool](false)\n"
        "    print(integer_value)\n    print(string_value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\nok\n"


def test_native_compiler_shares_generic_vtable_slots_across_consumers(tmp_path: Path) -> None:
    (tmp_path / "box.sl").write_text(
        "export class Box:\n    pub fn echo[T](self, value: T) -> T:\n        return value\n",
        encoding="utf-8",
    )
    (tmp_path / "number.sl").write_text(
        "from box import Box\nexport fn get() -> int32:\n    let box = Box()\n    return box.echo[int32](42)\n",
        encoding="utf-8",
    )
    (tmp_path / "text.sl").write_text(
        "from box import Box\nexport fn get() -> string:\n    let box = Box()\n    return box.echo[string]('ok')\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from number import get as get_number\nfrom text import get as get_text\n"
        "fn main() -> None:\n    print(get_number())\n    print(get_text())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\nok\n"


def test_native_compiler_chains_access_through_exported_module_value(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        "export let values: list[int32] = [42]\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import state\nfn main() -> None:\n    print(state.values.get(0))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_uses_module_function_as_callable_value(tmp_path: Path) -> None:
    (tmp_path / "math.sl").write_text(
        "export fn double(value: int32) -> int32:\n    return value * 2\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import math\nfn main() -> None:\n"
        "    let callback: Callable[int32, int32] = math.double\n"
        "    print(callback(21))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_calls_exported_callable_variable_through_module(tmp_path: Path) -> None:
    (tmp_path / "math.sl").write_text(
        "fn double(value: int32) -> int32:\n    return value * 2\n"
        "export let callback: Callable[int32, int32] = double\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import math\nfn main() -> None:\n    print(math.callback(21))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_propagates_record_layout_from_generic_return(tmp_path: Path) -> None:
    (tmp_path / "boxes.sl").write_text(
        "export record Box[T]:\n    value: T\n"
        "export fn wrap[T](value: T) -> Box[T]:\n"
        "    let box: Box[T] = Box { value: value }\n"
        "    return box\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from boxes import Box, wrap\nfn main() -> None:\n"
        "    let box: Box[int32] = wrap[int32](42)\n"
        "    print(box.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_links_protocol_adapters_from_multiple_consumers(tmp_path: Path) -> None:
    (tmp_path / "contracts.sl").write_text(
        "export protocol HasValue:\n    value: int32\n",
        encoding="utf-8",
    )
    (tmp_path / "box.sl").write_text("export class Box:\n    pub value: int32 = 9\n", encoding="utf-8")
    consumer_source = (
        "from contracts import HasValue\nfrom box import Box\n"
        "export fn read() -> int32:\n    let value: HasValue = Box()\n    return value.value\n"
    )
    (tmp_path / "left.sl").write_text(consumer_source, encoding="utf-8")
    (tmp_path / "right.sl").write_text(consumer_source, encoding="utf-8")

    result = run_program(
        tmp_path,
        "from left import read as read_left\nfrom right import read as read_right\n"
        "fn main() -> None:\n    print(read_left())\n    print(read_right())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "9\n9\n"


def test_native_compiler_runs_top_level_module_calls_in_order(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        "export let count: int32 = 0\n"
        "fn initialize() -> None:\n    count := 42\n    print('initialized')\n"
        "    return None\n"
        "initialize()\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from state import count\nfn main() -> None:\n    print('main')\n    print(count)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "initialized\nmain\n42\n"


def test_native_compiler_shares_mutable_export_across_import_forms(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text("export let count: int32 = 0\n", encoding="utf-8")

    result = run_program(
        tmp_path,
        "import state\nfrom state import count as imported_count\nfn main() -> None:\n"
        "    state.count := 7\n"
        "    print(imported_count)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_native_compiler_increments_imported_mutable_global(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text("export let count: int32 = 0\n", encoding="utf-8")

    result = run_program(
        tmp_path,
        "from state import count\nfn main() -> None:\n    count++\n    print(count)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


def test_native_compiler_overrides_method_from_transitive_imported_base(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base:\n    pub fn run() -> int32:\n        return 1\n",
        encoding="utf-8",
    )
    (tmp_path / "middle.sl").write_text(
        "from base import Base\nexport class Middle(Base):\n    marker: int32 = 0\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from middle import Middle\n"
        "class Leaf(Middle):\n    override pub fn run() -> int32:\n        return 2\n"
        "fn main() -> None:\n    let leaf = Leaf()\n    print(leaf.run())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n"


def test_native_compiler_resolves_transitive_base_with_same_named_class(tmp_path: Path) -> None:
    (tmp_path / "first.sl").write_text("export class Base:\n    marker: int32 = 0\n", encoding="utf-8")
    (tmp_path / "second.sl").write_text(
        "export class Base:\n    pub fn value() -> int32:\n        return 42\n",
        encoding="utf-8",
    )
    (tmp_path / "middle.sl").write_text(
        "from second import Base\nexport class Middle(Base):\n    marker: int32 = 1\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from first import Base\nfrom middle import Middle\n"
        "class Leaf(Middle):\n    marker: int32 = 2\n"
        "fn main() -> None:\n    let leaf = Leaf()\n    print(leaf.value())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_lowers_nested_private_record_layouts(tmp_path: Path) -> None:
    (tmp_path / "model.sl").write_text(
        "record Leaf:\n    value: int32 = 42\n"
        "record Inner:\n    leaf: Leaf = Leaf {}\n"
        "export record Outer:\n    inner: Inner = Inner {}\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from model import Outer\nfn main() -> None:\n    let outer = Outer {}\n    print(outer.inner.leaf.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_keeps_private_record_layout_when_local_name_collides(tmp_path: Path) -> None:
    (tmp_path / "model.sl").write_text(
        "record Inner:\n    value: int32 = 42\nexport record Outer:\n    inner: Inner = Inner { value: 42 }\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from model import Outer\n"
        "record Inner:\n    other: int32 = 7\n"
        "fn main() -> None:\n    let outer = Outer {}\n    print(outer.inner.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_does_not_emit_open_generic_record_layouts(tmp_path: Path) -> None:
    (tmp_path / "model.sl").write_text(
        "record Inner[T]:\n    value: T\nexport record Outer[T]:\n    inner: Inner[T]\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from model import Outer\nfn main() -> None:\n    print(42)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_updates_imported_mutable_global_with_postfix_increment(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text("export let count: int32 = 0\n", encoding="utf-8")

    result = run_program(
        tmp_path,
        "from state import count\nfn main() -> None:\n    count++\n    print(count)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


def test_native_compiler_runs_module_level_global_assignment(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text("export let count: int32 = 0\ncount := 42\n", encoding="utf-8")

    result = run_program(
        tmp_path,
        "from state import count\nfn main() -> None:\n    print(count)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_emits_generic_callee_used_by_generic_class_method(tmp_path: Path) -> None:
    (tmp_path / "identity.sl").write_text(
        "export fn identity[T](value: T) -> T:\n    return value\n",
        encoding="utf-8",
    )
    (tmp_path / "wrapper.sl").write_text(
        "from identity import identity\n"
        "export class Wrapper:\n"
        "    pub fn echo[T](self, value: T) -> T:\n        return identity[T](value)\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from wrapper import Wrapper\nfn main() -> None:\n"
        "    let wrapper = Wrapper()\n"
        "    print(wrapper.echo[int32](42))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_conforms_imported_class_to_aliased_protocol(tmp_path: Path) -> None:
    (tmp_path / "contracts.sl").write_text(
        "export protocol HasValue:\n    value: int32\n",
        encoding="utf-8",
    )
    (tmp_path / "box.sl").write_text(
        "export class Box:\n    pub value: int32 = 9\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from contracts import HasValue as H\nfrom box import Box\n"
        "fn read(item: H) -> int32:\n    return item.value\n"
        "fn main() -> None:\n    let box = Box()\n    print(read(box))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "9\n"


def test_native_compiler_conforms_imported_record_to_aliased_protocol(tmp_path: Path) -> None:
    (tmp_path / "contracts.sl").write_text(
        "export protocol HasValue:\n    value: int32\n",
        encoding="utf-8",
    )
    (tmp_path / "model.sl").write_text(
        "export record Box:\n    value: int32\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from contracts import HasValue as H\nfrom model import Box\n"
        "fn read(item: H) -> int32:\n    return item.value\n"
        "fn main() -> None:\n    let box: Box = Box { value: 9 }\n    print(read(box))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "9\n"


def test_native_compiler_conforms_module_qualified_class_to_protocol_method(tmp_path: Path) -> None:
    (tmp_path / "box.sl").write_text(
        "export class Box:\n    pub fn get(self) -> int32:\n        return 9\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import box\n"
        "protocol HasValue:\n    fn get(self) -> int32\n"
        "fn read(item: HasValue) -> int32:\n    return item.get()\n"
        "fn main() -> None:\n    let value: HasValue = box.Box()\n    print(read(value))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "9\n"
