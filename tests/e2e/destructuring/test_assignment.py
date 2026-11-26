"""Assignment coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


@pytest.mark.parametrize(("left", "operator", "expected"), [("false", "and", "3\n"), ("true", "or", "3\n")])
def test_logical_short_circuit_skips_postfix(tmp_path, left, operator, expected):
    run_asan(
        tmp_path,
        f"""fn main() -> None:
    let size = 3
    if {left} {operator} size++ == 3:
        print(1)
    print(size)
""",
        ("1\n" if operator == "or" else "") + expected,
    )


def test_swap_managed_bindings_preserves_both_values(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let a = `first {1}`
    let b = `second {2}`
    (a, b) := (b, a)
    print(a)
    print(b)
""",
        "second 2\nfirst 1\n",
    )


def test_assignment_evaluates_rhs_once_and_handles_rest(tmp_path):
    run_asan(
        tmp_path,
        """fn values() -> tuple[int32, int32, int32]:
    print(7)
    return (1, 2, 3)
fn main() -> None:
    let first = 0
    let rest = (0, 0)
    (first, ...rest) := values()
    let (second, third) = rest
    print(first)
    print(second)
    print(third)
""",
        "7\n1\n2\n3\n",
    )


def test_record_assignment_coerces_before_writing(tmp_path):
    run_asan(
        tmp_path,
        """record Pair:
    first: int32
    second: int32
fn main() -> None:
    let left: int64 = 0
    let right: int32 = 0
    Pair { first: left, second: right } := Pair { first: 1, second: 2 }
    print(left)
    print(right)
""",
        "1\n2\n",
    )


def test_assignment_converts_none_to_absent_option(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let value: Option[int32] = 1
    (value,) := (None,)
    print(value ?? 9)
""",
        "9\n",
    )


def test_assignment_converts_nested_none_to_absent_option(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let value: tuple[Option[int32]] = (1,)
    (value,) := ((None,),)
    let (item,) = value
    print(item ?? 9)
""",
        "9\n",
    )


def test_assignment_rejects_out_of_range_integer(tmp_path):
    from tests.e2e.native_harness import run_program

    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value = 0
    (value,) := (2147483648,)
""",
    )
    assert result.returncode != 0
    assert "range" in result.stderr.lower()


def test_destructuring_leading_zero_decimal_reaches_codegen(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let (value,) = (01,)
    print(value)
""",
        "1\n",
    )


def test_nested_tuple_copy_preserves_string_next_to_list(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let ((label, values),) = ((`hello {42}`, [1, 2]),)
    print(label)
    print(values)
""",
        "hello 42\n[1, 2]\n",
    )


def test_record_tuple_field_copy_preserves_string_next_to_list(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    value: tuple[string, list[int32]]
fn main() -> None:
    let box = Box { value: (`hello {42}`, [1, 2]) }
    let (label, values) = box.value
    print(label)
    print(values)
""",
        "hello 42\n[1, 2]\n",
    )


def test_assignment_discards_void_call_once(tmp_path):
    run_asan(
        tmp_path,
        """fn side() -> None:
    print(7)
    return None
fn main() -> None:
    let value = 0
    (value, _) := (1, side())
    print(value)
""",
        "7\n1\n",
    )


def test_assignment_infers_empty_list_from_destination(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let items: list[int32] = [1]
    (items,) := ([],)
    print(items.len())
""",
        "0\n",
    )


@pytest.mark.parametrize(("kind", "value"), [("int32", "-2147483648"), ("int64", "-9223372036854775808")])
def test_assignment_signed_minimum_literal(tmp_path, kind, value):
    run_asan(
        tmp_path,
        f"""fn main() -> None:
    let value: {kind} = 0
    (value,) := ({value},)
    print(value)
""",
        f"{value}\n",
    )


def test_assignment_wide_literal_and_immutable_constant(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    const source = 2
    let wide: int64 = 0
    let narrow: int8 = 0
    (wide, narrow) := (2147483648, source + 1)
    print(wide)
    print(narrow)
""",
        "2147483648\n3\n",
    )


def test_assignment_converts_list_element_layout_inside_result(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let source: Result[list[int32], string] = Ok([1])
    let target: Result[list[float32], string] = Ok([0.0])
    (target,) := (source,)
    match target:
        Ok(values) => print(values.get(0) == 1.0)
        _ => print(false)
""",
        "true\n",
    )


def test_assignment_converts_list_element_layout_inside_option(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let source: Option[list[int32]] = [1]
    let target: Option[list[float32]] = [0.0]
    (target,) := (source,)
    let values = target ?? [0.0]
    print(values.get(0) == 1.0)
""",
        "true\n",
    )


def test_assignment_converts_fixed_tuple_to_optional_variadic(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let value: Option[tuple[int32, ...]] = None
    (value,) := ((3, 4),)
    let (head, ...tail) = value ?? (1, 2)
    print(head)
""",
        "3\n",
    )


def test_assignment_converts_variadic_tuple_element_layout(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let source: tuple[int32, ...] = (1, 2)
    let target: tuple[float32, ...] = (0.0,)
    (target,) := (source,)
    let (head, ...tail) = target
    print(head == 1.0)
""",
        "true\n",
    )


def test_assignment_collapses_boolean_junction(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let flag: bool = false
    (flag,) := (any(true, false),)
    print(flag)
""",
        "true\n",
    )


def test_assignment_retypes_junction_before_distribution(tmp_path):
    run_asan(
        tmp_path,
        """fn read(value: float32) -> int32:
    return 1
fn main() -> None:
    let source = any(1, 2)
    let target = any(0.0, 0.0)
    (target,) := (source,)
    print(read(target))
""",
        "any(1, 1)\n",
    )


def test_assignment_accepts_in_range_narrow_integer_literal(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let value: int8 = 0
    (value,) := (2,)
    print(value)
""",
        "2\n",
    )


def test_assignment_rejects_out_of_range_narrow_integer(tmp_path):
    from tests.e2e.native_harness import run_program

    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: int8 = 0
    (value,) := (128,)
""",
    )
    assert result.returncode != 0
    assert "out of range" in result.stderr


def test_assignment_converts_class_to_protocol(tmp_path):
    run_asan(
        tmp_path,
        """protocol Readable:
    fn read(self) -> int32
class Box:
    pub fn read(self) -> int32:
        return 42
fn main() -> None:
    let value: Readable = Box()
    (value,) := (Box(),)
    print(value.read())
""",
        "42\n",
    )


def test_assignment_converts_fixed_tuple_to_variadic(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let value: tuple[int32, ...] = (1, 2)
    (value,) := ((3, 4),)
    let (first, ...tail) = value
    print(first)
""",
        "3\n",
    )


def test_assignment_converts_managed_fixed_tuple_to_variadic(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let value: tuple[string, ...] = (`old {1}`,)
    (value,) := ((`first {2}`, `second {3}`),)
    let (first, ...tail) = value
    print(first)
""",
        "first 2\n",
    )


def test_assignment_widens_fixed_tuple_elements_for_variadic_target(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let value: tuple[int64, ...] = (1,)
    let source: tuple[int32, int32] = (3, 4)
    (value,) := (source,)
    let (first, ...tail) = value
    print(first)
""",
        "3\n",
    )


def test_variadic_complex_typeops_prerequisite(tmp_path):
    result = run_program(tmp_path, """fn main() -> None:
    let value: tuple[complex, ...] = (1i,)
""")
    if result.returncode != 0 and "TypeOps does not support 'complex' yet" in result.stderr:
        pytest.xfail("docs/examples/02-intermediate/18-destructuring.sl: variadic complex TypeOps unavailable")
    assert result.returncode == 0, result.stderr


def test_assignment_converts_fixed_integers_to_variadic_complex(tmp_path):
    prerequisite = tmp_path / "prerequisite"
    prerequisite.mkdir()
    result = run_program(prerequisite, """fn main() -> None:
    let value: tuple[complex, ...] = (1i,)
""")
    if result.returncode != 0 and "TypeOps does not support 'complex' yet" in result.stderr:
        pytest.skip("variadic complex TypeOps prerequisite unavailable")
    assert result.returncode == 0, result.stderr
    try:
        run_asan(
            tmp_path,
            """fn main() -> None:
    let value: tuple[complex, ...] = (1i,)
    let source: tuple[int32, int32] = (3, 4)
    (value,) := (source,)
    let (first, ...tail) = value
    print(first)
""",
            "3+0i\n",
        )
    except AssertionError as error:
        if "TypeOps does not support 'complex' yet" not in str(error):
            raise
        pytest.xfail("docs/examples/02-intermediate/18-destructuring.sl: variadic complex TypeOps unavailable")
    pytest.fail("Variadic complex TypeOps now works; remove the expected failure")


def test_error_in_rhs_does_not_write_any_target(tmp_path):
    run_asan(
        tmp_path,
        """fn fail() -> Result[int32, string]:
    return Err(`failed {9}`)
fn run() -> Result[int32, string]:
    let a = 1
    let b = 2
    try:
        (a, b) := (8, try fail())
    catch Err(error):
        print(a)
        print(b)
    return Ok(0)
fn main() -> None:
    run()
""",
        "1\n2\n",
    )


def test_error_in_rhs_releases_managed_values_without_writing_targets(tmp_path):
    run_asan(
        tmp_path,
        """fn fail() -> Result[string, string]:
    return Err(`failed {9}`)
fn run() -> Result[int32, string]:
    let a = `old {1}`
    let b = `old {2}`
    try:
        (a, b) := (`new {3}`, try fail())
    catch Err(error):
        print(a)
        print(b)
    return Ok(0)
fn main() -> None:
    run()
""",
        "old 1\nold 2\n",
    )


def test_assignment_freezes_rhs_before_later_side_effect(tmp_path):
    run_asan(
        tmp_path,
        """let text = `old {1}`
fn change() -> string:
    text := `new {2}`
    return `other {3}`
fn main() -> None:
    let first = `first {4}`
    let second = `second {5}`
    (first, second) := (text, change())
    print(first)
    print(second)
    print(text)
""",
        "old 1\nother 3\nnew 2\n",
    )


def test_assignment_updates_imported_bindings(tmp_path):
    (tmp_path / "state.sl").write_text("export let (a, b) = (1, 2)\n")
    run_asan(
        tmp_path,
        """from state import a, b
fn main() -> None:
    (a, b) := (b, a)
    print(a)
    print(b)
""",
        "2\n1\n",
    )


def test_module_initializer_performs_destructuring_assignment(tmp_path):
    (tmp_path / "state.sl").write_text("export let (a, b) = (1, 2)\n(a, b) := (b, a)\n")
    run_asan(
        tmp_path,
        """from state import a, b
fn main() -> None:
    print(a)
    print(b)
""",
        "2\n1\n",
    )


def test_assignment_updates_captured_bindings(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let a = `first {1}`
    let b = `second {2}`
    fn swap() -> None:
        (a, b) := (b, a)
        print(a)
        print(b)
        return None
    swap()
""",
        "second 2\nfirst 1\n",
    )


def test_assignment_keeps_owned_nested_record_values(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    text: string
    number: complex
fn make() -> Box:
    return Box { text: `next {42}`, number: 3i }
fn main() -> None:
    let text = `old {1}`
    let number = 2i
    Box { text, number } := make()
    print(text)
    print(number)
""",
        "next 42\n0+3i\n",
    )


def test_class_pattern_extracts_inherited_and_managed_fields(tmp_path):
    run_asan(
        tmp_path,
        """class Base:
    pub number: int32 = 7
class Derived(Base):
    pub text: string
    fn new(text: string):
        self.text = text
fn make() -> Derived:
    return Derived(`hello {42}`)
fn main() -> None:
    let Base { number } = make()
    const Derived { text } = make()
    print(number)
    print(text)
""",
        "7\nhello 42\n",
    )


def test_generic_class_pattern_keeps_field_after_receiver_is_released(tmp_path):
    run_asan(
        tmp_path,
        """class Box[T]:
    pub value: T
    fn new(value: T):
        self.value = value
fn main() -> None:
    let Box { value } = Box[string](`hello {42}`)
    print(value)
""",
        "hello 42\n",
    )


def test_class_pattern_acquires_field_from_owned_match(tmp_path):
    run_asan(
        tmp_path,
        """class Box:
    pub value: string
    fn new(value: string):
        self.value = value
fn main() -> None:
    let box = Box(`hello {42}`)
    let Box { value } = match true:
        _ => box
    print(value)
    print(box.value)
""",
        "hello 42\nhello 42\n",
    )


def test_generic_inherited_class_pattern_uses_concrete_field_type(tmp_path):
    run_asan(
        tmp_path,
        """class Base[T]:
    pub value: T
    fn new(value: T):
        self.value = value
class Child[U](Base[U]):
    fn new(value: U):
        super(value)
fn main() -> None:
    let child = Child[string](`hello {42}`)
    let Base { value } = child
    print(value)
""",
        "hello 42\n",
    )


def test_imported_class_pattern_extracts_public_field(tmp_path):
    (tmp_path / "model.sl").write_text("""export class Box:
    pub value: string
    fn new(value: string):
        self.value = value
""")
    run_asan(
        tmp_path,
        """from model import Box as Container
fn main() -> None:
    let Container { value } = Container(`hello {42}`)
    print(value)
""",
        "hello 42\n",
    )


def test_variadic_head_and_optional_tail(tmp_path):
    run_asan(
        tmp_path,
        """fn inspect(values: tuple[int32, ...]) -> None:
    let (head, ...tail) = values
    let empty: Option[tuple[int32, ...]] = None
    print(head)
    print(tail == empty)
    return None
fn main() -> None:
    inspect((1,))
    inspect((2, 3, 4))
""",
        "1\ntrue\n2\nfalse\n",
    )


def test_variadic_tuple_managed_elements_remain_frozen(tmp_path):
    run_asan(
        tmp_path,
        """fn inspect(values: tuple[list[int32], ...]) -> None:
    const (head, ...tail) = values
    let empty: Option[tuple[list[int32], ...]] = None
    let expected: Option[tuple[list[int32], ...]] = ([2],)
    print(head)
    print(tail == empty)
    print(tail == expected)
    return None
fn main() -> None:
    let first = [1]
    let second = [2]
    let values: tuple[list[int32], ...] = (first, second)
    first.append(3)
    second.append(4)
    inspect(values)
""",
        "[1]\nfalse\ntrue\n",
    )


def test_variadic_discarded_head_and_tail(tmp_path):
    run_asan(
        tmp_path,
        """fn inspect(values: tuple[string, ...]) -> None:
    let (_, ...tail) = values
    let empty: Option[tuple[string, ...]] = None
    print(tail == empty)
    let (head, ..._) = values
    print(head)
    return None
fn main() -> None:
    inspect((`hello {42}`,))
    inspect((`first {1}`, `second {2}`))
""",
        "true\nhello 42\nfalse\nfirst 1\n",
    )


def test_variadic_temporary_and_boolean_head(tmp_path):
    run_asan(
        tmp_path,
        """fn make() -> tuple[bool, ...]:
    let values: tuple[bool, ...] = (true, false)
    return values
fn main() -> None:
    let (head, ...tail) = make()
    let empty: Option[tuple[bool, ...]] = None
    print(head)
    print(tail == empty)
""",
        "true\nfalse\n",
    )


def test_exported_variadic_head_and_tail(tmp_path):
    (tmp_path / "state.sl").write_text("""let values: tuple[int32, ...] = (2, 3)
export const (head, ...tail) = values
""")
    run_asan(
        tmp_path,
        """from state import head, tail
fn main() -> None:
    let empty: Option[tuple[int32, ...]] = None
    print(head)
    print(tail == empty)
""",
        "2\nfalse\n",
    )


def test_variadic_owned_match_result_preserves_tail(tmp_path):
    run_asan(
        tmp_path,
        """fn make() -> tuple[string, ...]:
    let values: tuple[string, ...] = (`first {1}`, `second {2}`)
    return values
fn main() -> None:
    let (head, ...tail) = match true:
        _ => make()
    let empty: Option[tuple[string, ...]] = None
    print(head)
    print(tail == empty)
""",
        "first 1\nfalse\n",
    )


def test_variadic_pattern_nested_in_owned_record(tmp_path):
    run_asan(
        tmp_path,
        """record Envelope:
    values: tuple[string, ...]
fn make() -> Envelope:
    let values: tuple[string, ...] = (`first {1}`, `second {2}`)
    return Envelope { values: values }
fn main() -> None:
    let Envelope { values: (head, ...tail) } = make()
    let empty: Option[tuple[string, ...]] = None
    print(head)
    print(tail == empty)
""",
        "first 1\nfalse\n",
    )


def test_variadic_class_head_keeps_snapshot_alive(tmp_path):
    run_asan(
        tmp_path,
        """class Box:
    pub number: int32
    fn new(number: int32):
        self.number = number
fn inspect(values: tuple[Box, ...]) -> None:
    let (head, ..._) = values
    print(head.number)
    return None
fn main() -> None:
    let original = Box(7)
    let values: tuple[Box, ...] = (original,)
    original.number := 9
    inspect(values)
""",
        "7\n",
    )


def test_variadic_assignment_stages_head_and_optional_tail(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let values: tuple[int32, ...] = (2, 3)
    let head = 0
    let tail: Option[tuple[int32, ...]] = None
    (head, ...tail) := values
    let empty: Option[tuple[int32, ...]] = None
    print(head)
    print(tail == empty)
""",
        "2\nfalse\n",
    )
