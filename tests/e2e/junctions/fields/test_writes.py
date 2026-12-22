from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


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
def test_native_compiler_writes_fields_to_junction_receivers(tmp_path: Path) -> None:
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
    let counters: any[Counter] = any(Counter(1), Counter(2))
    counters.value := 7
    print(counters.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_snapshots_junction_write_value_before_aliasing_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: complex = complex(5.0, 0.0)

    pub fn is_five(self) -> bool:
        return self.value == complex(5.0, 0.0)

fn main() -> None:
    let first: Box = Box()
    let second: Box = Box()
    second.value := complex(9.0, 0.0)
    let boxes: any[Box] = any(first, second)
    print(boxes.is_five())
    boxes.value := first.value
    print(boxes.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false)\nany(true, true)\n"


@E2E_SKIP
def test_native_compiler_writes_none_to_option_fields_on_junctions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    extra: Option[int32]

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    boxes.extra := None
    print('written')
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "written\n"


@E2E_SKIP
def test_native_compiler_preserves_assigned_value_for_empty_junctions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Item:
    name: string = ''

fn main() -> None:
    let items: any[Item] = any()
    let assigned: string = (items.name := `created`)
    print(assigned)
    print(items.name := `called`)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "created\ncalled\n"


@E2E_SKIP
def test_native_compiler_releases_managed_junction_write_call_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Item:
    name: string = ''

fn measure(value: int32, name: string) -> int32:
    return value + int32(len(name))

fn main() -> None:
    let items: any[Item] = any(Item(), Item())
    let values: any[int32] = measure(any(1, 2), items.name := `ok`)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(3, 4)\n"
