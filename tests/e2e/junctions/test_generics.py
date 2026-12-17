from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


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
def test_native_compiler_infers_generic_alternatives_with_repeated_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn accept[T, U](values: any[T, U]) -> int32:
    return 1

fn main() -> None:
    print(accept(any(1, 'x', 2)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


@E2E_SKIP
def test_native_compiler_infers_generic_alternatives_independent_of_member_order(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn accept[T](values: any[T, string]) -> int32:
    return 1

fn main() -> None:
    print(accept(any('x', 1)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


@E2E_SKIP
def test_native_compiler_accepts_empty_junction_after_binding_generic_type(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn accept[T](value: T, choices: any[T]) -> T:
    return value

fn main() -> None:
    print(accept(1, any()))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


@E2E_SKIP
def test_native_compiler_constructs_junction_from_generic_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn wrap[T](value: T) -> any[T]:
    return any(value)

fn main() -> None:
    print(wrap[int32](7))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7)\n"


@E2E_SKIP
def test_native_compiler_stores_junction_from_generic_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn wrap[T](value: T) -> any[T]:
    let choices: any[T] = any(value)
    return choices

fn main() -> None:
    print(wrap[int32](7))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7)\n"


@E2E_SKIP
def test_native_compiler_calls_generic_method_on_temporary_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    pub fn echo[T](self, value: T) -> T:
        return value

fn main() -> None:
    print(any(Box()).echo[int32](7))
    let values: any[Box] = any(Box(), Box())
    print(values[0].echo[int32](8))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7)\nany(8)\n"


@E2E_SKIP
def test_native_compiler_specializes_chained_generic_temporary_methods(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    pub value: int32 = 7

    pub fn echo[T](self, other: T) -> Box:
        return self

fn main() -> None:
    let result: any[Box] = any(Box()).echo[int32](1).echo[int64](int64(2))
    print(result.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7)\n"


@E2E_SKIP
def test_native_compiler_infers_generic_class_with_empty_junction_argument(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box[T]:
    pub value: T

    fn new(value: T, choices: any[T]) -> Box[T]:
        self.value = value
        return self

fn main() -> None:
    let box = Box(1, any())
    print(box.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


@E2E_SKIP
def test_native_compiler_specializes_callable_with_lowercase_type(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class widget:
    pub value: int32 = 7

fn identity[T](value: T) -> T:
    return value

fn main() -> None:
    let callback = identity[widget]
    let result: widget = callback(widget())
    print(result.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


@E2E_SKIP
def test_native_compiler_calls_generic_function_with_lowercase_type(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class widget:
    pub value: int32 = 7

fn identity[T](value: T) -> T:
    return value

fn main() -> None:
    let result: widget = identity[widget](widget())
    print(result.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


@E2E_SKIP
def test_native_compiler_specializes_callable_with_uppercase_type(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Widget:
    pub value: int32 = 7

fn identity[T](value: T) -> T:
    return value

fn main() -> None:
    let callback = identity[Widget]
    let result: Widget = callback(Widget())
    print(result.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


@E2E_SKIP
def test_native_compiler_specializes_callable_with_multiple_lowercase_types(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class widget:
    pub value: int32 = 7

class gadget:
    pub value: int32 = 9

fn choose[T, U](first: T, second: U) -> T:
    return first

fn main() -> None:
    let callback = choose[widget, gadget]
    let result: widget = callback(widget(), gadget())
    print(result.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


@E2E_SKIP
def test_native_compiler_specializes_callable_with_nested_lowercase_type(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class widget[T]:
    pub value: T

    fn new(value: T) -> widget[T]:
        self.value = value
        return self

fn identity[T](value: T) -> T:
    return value

fn main() -> None:
    let callback = identity[widget[int32]]
    let value: widget[int32] = callback(widget[int32](7))
    print(value.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


@E2E_SKIP
def test_native_compiler_specializes_callable_with_two_nested_lowercase_types(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class gadget:
    pub value: int32 = 7

class widget[T]:
    pub value: T

    fn new(value: T) -> widget[T]:
        self.value = value
        return self

fn identity[T](value: T) -> T:
    return value

fn main() -> None:
    let callback = identity[widget[gadget]]
    let result: widget[gadget] = callback(widget[gadget](gadget()))
    print(result.value.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"
