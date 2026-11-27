"""Call argument scope coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("access", ["box.consume", "optional?.consume"])
def test_method_spread_contextualizes_empty_junction(tmp_path, access):
    run_asan(
        tmp_path,
        f"""class Box:
    pub fn consume(self, value: any[int32]) -> int32:
        return 7
fn main() -> None:
    let box = Box()
    let optional: Option[Box] = box
    let result = {access}(...(any(),))
    print({('result ?? 0' if '?.' in access else 'result')})
""",
        "7\n",
    )


def test_empty_junction_inside_spread_uses_parameter_type(tmp_path):
    run_asan(
        tmp_path,
        """fn consume(value: any[int32]) -> int32:
    return 7
fn main() -> None:
    print(consume(...(any(),)))
""",
        "7\n",
    )


def test_result_spread_preserves_wide_positional_literal(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let result: Result[int64, int32] = Ok(...(), 2147483648)
    match result:
        Ok(value) => print(value)
        Err(error) => print(error)
        _ => print(0)
""",
        "2147483648\n",
    )


def test_spread_record_into_protocol_parameter(tmp_path):
    run_asan(
        tmp_path,
        """protocol Sized:
    length: int32
record Dimensions:
    length: int32
fn read(value: Sized) -> int32:
    return value.length
fn main() -> None:
    print(read(...(Dimensions { length: 7 },)))
""",
        "7\n",
    )


def test_variadic_default_from_fixed_tuple_spread_argument(tmp_path):
    run_asan(
        tmp_path,
        """fn first(x: tuple[int32], y: tuple[int32, ...] = x) -> int32:
    let (head, ..._) = y
    return head
fn main() -> None:
    print(first(...((7,),)))
""",
        "7\n",
    )


@pytest.mark.parametrize("arguments", ["1, first", "...(1,), first", "1, ...(first,)"])
def test_explicit_argument_uses_caller_scope(tmp_path, arguments):
    run_asan(
        tmp_path,
        f"""fn combine(first: int32, second: int32) -> int32:
    return second
fn main() -> None:
    let first = 9
    print(combine({arguments}))
""",
        "9\n",
    )


@pytest.mark.parametrize("arguments", ["1", "...(1,)"])
def test_default_argument_uses_callee_parameter(tmp_path, arguments):
    run_asan(
        tmp_path,
        f"""fn combine(first: int32, second: int32 = first) -> int32:
    return second
fn main() -> None:
    let first = 9
    print(combine({arguments}))
""",
        "1\n",
    )


@pytest.mark.parametrize("caller", ["", "    let first = Box { value: 9 }\n"])
def test_default_member_reads_callee_parameter(tmp_path, caller):
    run_asan(
        tmp_path,
        f"""record Box:
    value: int32
fn combine(first: Box, second: int32 = first.value) -> int32:
    return second
fn main() -> None:
{caller}    print(combine(...(Box {{ value: 1 }},)))
""",
        "1\n",
    )


def test_default_calls_earlier_callable_parameter(tmp_path):
    run_asan(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1
fn apply(action: Callable[int32, int32], value: int32 = action(1)) -> int32:
    return value
fn main() -> None:
    print(apply(...(increment,)))
""",
        "2\n",
    )


def test_default_distributed_method_uses_callee_parameter(tmp_path):
    run_asan(
        tmp_path,
        """class Box:
    pub value: int32
    fn new(value: int32):
        self.value = value
    pub fn add(self, offset: int32) -> int32:
        return self.value + offset
fn apply(box: Box, result: any[int32, int32] = box.add(...(any(1, 2),))) -> any[int32, int32]:
    return result
fn main() -> None:
    let box = Box(9)
    print(apply(...(Box(1),)))
""",
        "any(2, 3)\n",
    )


def test_default_member_uses_global_not_later_parameter(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    value: int32
let box = Box { value: 9 }
fn combine(first: int32 = box.value, box: Box = Box { value: 8 }) -> int32:
    return first
fn main() -> None:
    let box = Box { value: 7 }
    print(combine(...(), box=Box { value: 1 }))
""",
        "9\n",
    )


def test_assignment_argument_keeps_destination_alive_after_spread_call(tmp_path):
    run_asan(
        tmp_path,
        """fn show(value: string, number: int32) -> int32:
    return number
fn main() -> None:
    let value = `old {1}`
    let number = show((value := `new {2}`), ...(3,))
    print(value)
    print(number)
""",
        "new 2\n3\n",
    )


def test_method_default_reads_callee_receiver(tmp_path):
    run_asan(
        tmp_path,
        """class Box:
    pub value: int32
    fn new(value: int32):
        self.value = value
    pub fn read(self, number: int32 = self.value) -> int32:
        return number
    pub fn compare(self, other: Box) -> int32:
        return other.read(...())
fn main() -> None:
    let first = Box(9)
    let second = Box(1)
    print(first.compare(second))
""",
        "1\n",
    )


def test_local_function_captures_write_only_destructuring_destination(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let captured = 0
    fn update() -> None:
        (captured,) := (7,)
        return None
    update()
    print(captured)
""",
        "0\n",
    )


def test_local_function_captures_write_only_tuple_rest(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let captured = (0,)
    fn update() -> None:
        (...captured,) := (7,)
        return None
    update()
    let (original,) = captured
    print(original)
""",
        "0\n",
    )


def test_local_function_captures_write_only_record_rest(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    value: int32
fn main() -> None:
    let captured = Box { value: 0 }
    fn update() -> None:
        Box { ...captured: Box } := Box { value: 7 }
        return None
    update()
    print(captured.value)
""",
        "0\n",
    )


def test_spread_fixed_tuple_to_optional_variadic_parameter(tmp_path):
    run_asan(
        tmp_path,
        """fn head(values: Option[tuple[int32, ...]]) -> int32:
    let (first, ...tail) = values ?? (1, 2)
    return first
fn main() -> None:
    let values = (3, 4)
    print(head(...(values,)))
""",
        "3\n",
    )


def test_spread_list_argument_converts_element_layout(tmp_path):
    run_asan(
        tmp_path,
        """fn read(values: list[float32]) -> bool:
    return values.get(0) == 1.0
fn main() -> None:
    let values: list[int32] = [1]
    print(read(...(values,)))
""",
        "true\n",
    )


def test_positional_fixed_tuple_to_optional_variadic_after_empty_spread(tmp_path):
    run_asan(
        tmp_path,
        """fn head(value: Option[tuple[int32, ...]]) -> int32:
    let (first, ...tail) = value ?? (1,)
    return first
fn main() -> None:
    let fixed = (3, 4)
    print(head(...(), fixed))
""",
        "3\n",
    )


def test_positional_fixed_tuple_after_empty_spread_to_variadic(tmp_path):
    run_asan(
        tmp_path,
        """fn head(values: tuple[int32, ...]) -> int32:
    let (first, ...tail) = values
    return first
fn main() -> None:
    let values = (3, 4)
    print(head(...(), values))
""",
        "3\n",
    )


def test_positional_temporary_fixed_tuple_after_empty_spread(tmp_path):
    run_asan(
        tmp_path,
        """fn make() -> tuple[string, string]:
    return (`hello {1}`, `world {2}`)
fn head(values: tuple[string, ...]) -> string:
    let (first, ...tail) = values
    return first
fn main() -> None:
    print(head(...(), make()))
""",
        "hello 1\n",
    )


def test_nested_junction_receiver_passes_junction_parameter_whole(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn consume(self, values: all[int32, int32]) -> int32:
        return 1
fn main() -> None:
    let receivers = any(all(Counter()))
    let args = (all(1, 2),)
    print(receivers.consume(...args))
""",
        "any(all(1))\n",
    )


def test_nested_callable_junction_passes_junction_parameter_whole(tmp_path):
    run_asan(
        tmp_path,
        """fn consume(values: all[int32, int32]) -> int32:
    return 1
fn main() -> None:
    let callbacks = any(all(consume))
    print(callbacks(...(all(1, 2),)))
""",
        "any(all(1))\n",
    )


def test_callable_junction_preserves_whole_junction_return(tmp_path):
    run_asan(
        tmp_path,
        """fn consume(values: all[int32, int32]) -> all[int32, int32]:
    return values
fn main() -> None:
    let callbacks = any(consume, consume)
    print(callbacks(...(all(1, 2),)))
""",
        "any(all(1, 2), all(1, 2))\n",
    )


def test_method_junction_preserves_whole_junction_return(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn consume(self, values: all[int32, int32]) -> all[int32, int32]:
        return values
fn main() -> None:
    let receivers = any(Counter(), Counter())
    print(receivers.consume(...(all(1, 2),)))
""",
        "any(all(1, 2), all(1, 2))\n",
    )


@pytest.mark.parametrize("arguments", ["...(1, 2)", "...(), 1, ...(2,)"])
def test_callable_junction_expands_tuple_spreads(tmp_path, arguments):
    run_asan(
        tmp_path,
        f"""fn add(left: int32, right: int32) -> int32:
    return left + right
fn main() -> None:
    let callbacks = any(add, add)
    print(callbacks({arguments}))
""",
        "any(3, 3)\n",
    )


@pytest.mark.parametrize("arguments", ["flags(), 7", "flags(), ...(7,)"])
def test_callable_junction_collapses_boolean_argument_once(tmp_path, arguments):
    run_asan(
        tmp_path,
        f"""fn flags() -> any[bool, bool]:
    print(9)
    return any(true, false)
fn select(flag: bool, number: int32) -> int32:
    if flag:
        return number
    else:
        return 0
fn main() -> None:
    let callbacks = any(select, select)
    print(callbacks({arguments}))
""",
        "9\nany(7, 7)\n",
    )


@pytest.mark.parametrize("value", ["2147483648", "-2147483649"])
def test_call_spread_preserves_wide_integer_literal(tmp_path, value):
    run_asan(
        tmp_path,
        f"""fn echo(value: int64) -> int64:
    return value
fn main() -> None:
    print(echo(...({value},)))
""",
        f"{value}\n",
    )


def test_call_spread_contextualizes_nested_tuple_integer(tmp_path):
    run_asan(
        tmp_path,
        """fn echo(value: tuple[int64]) -> int64:
    let (number,) = value
    return number
fn main() -> None:
    print(echo(...((2147483648,),)))
""",
        "2147483648\n",
    )


@pytest.mark.parametrize(
    ("type_name", "literal", "access"),
    [
        ("list[int64]", "[2147483648]", "value.get(0)"),
        ("array[int64, 1]", "![2147483648]", "value.get(0)"),
        ("map[int32, int64]", "{1: 2147483648}", "value.get(1, 0)"),
        ("tuple[int64, ...]", "(2147483648,)", "first"),
    ],
)
def test_spread_contextualizes_wide_integer_in_aggregate(tmp_path, type_name, literal, access):
    destructure = "    let (first, ..._) = value\n" if type_name.startswith("tuple") else ""
    run_asan(
        tmp_path,
        f"""fn echo(value: {type_name}) -> int64:
{destructure}    return {access}
fn main() -> None:
    print(echo(...({literal},)))
""",
        "2147483648\n",
    )


def test_spread_contextualizes_wide_map_key(tmp_path):
    run_asan(
        tmp_path,
        """fn echo(value: map[int64, int32]) -> int32:
    return value.get(2147483648, 0)
fn main() -> None:
    print(echo(...({2147483648: 1},)))
""",
        "1\n",
    )


def test_spread_contextualizes_wide_list_with_nested_spread(tmp_path):
    run_asan(
        tmp_path,
        """fn echo(value: list[int64]) -> int64:
    return value.get(1)
fn main() -> None:
    let initial: list[int32] = [1]
    print(echo(...([...initial, 2147483648],)))
""",
        "2147483648\n",
    )


@pytest.mark.parametrize("argument", ["[...[2147483648]]", "...([...[2147483648]],)"])
def test_nested_literal_spread_preserves_wide_integer(tmp_path, argument):
    run_asan(
        tmp_path,
        f"""fn echo(value: list[int64]) -> int64:
    return value.get(0)
fn main() -> None:
    print(echo({argument}))
""",
        "2147483648\n",
    )


def test_result_constructor_spread_contextualizes_wide_integer(tmp_path):
    run_asan(
        tmp_path,
        """fn value() -> Result[int64, int32]:
    return Ok(...(2147483648,))
fn main() -> None:
    match value():
        Ok(number) => print(number)
        _ => print(0)
""",
        "2147483648\n",
    )


@pytest.mark.parametrize("call", ["box.echo(...(2147483648,))", "read(...(2147483648,))"])
def test_call_spread_wide_integer_to_method_and_option(tmp_path, call):
    run_asan(
        tmp_path,
        f"""class Box:
    pub fn echo(self, value: int64) -> int64:
        return value
fn read(value: Option[int64]) -> int64:
    return value ?? 0
fn main() -> None:
    let box = Box()
    print({call})
""",
        "2147483648\n",
    )


def test_call_spread_wide_integer_to_float(tmp_path):
    run_asan(
        tmp_path,
        """fn read(value: float64) -> bool:
    let target: int64 = 2147483648
    return int64(value) == target
fn main() -> None:
    print(read(...(2147483648,)))
""",
        "true\n",
    )


def test_spread_wide_integer_to_nested_option(tmp_path):
    run_asan(
        tmp_path,
        """fn read(value: Option[Option[int64]]) -> int64:
    return (value ?? None) ?? 0
fn main() -> None:
    print(read(...(2147483648,)))
""",
        "2147483648\n",
    )


def test_spread_integer_beyond_int64_to_float(tmp_path):
    run_asan(
        tmp_path,
        """fn read(value: float64) -> bool:
    let expected: float64 = 9223372036854775808.0
    return value == expected
fn main() -> None:
    print(read(...(9223372036854775808,)))
""",
        "true\n",
    )


@pytest.mark.parametrize("argument", ["(3, 4)", "...((3, 4),)"])
def test_optional_variadic_tuple_default_uses_fixed_tuple_parameter(tmp_path, argument):
    run_asan(
        tmp_path,
        f"""fn head(source: tuple[int32, int32], values: Option[tuple[int32, ...]] = source) -> int32:
    let (first, ...tail) = values ?? (9,)
    return first
fn main() -> None:
    print(head({argument}))
""",
        "3\n",
    )


def test_optional_variadic_tuple_literal_default_released_once(tmp_path):
    run_asan(
        tmp_path,
        """fn head(values: Option[tuple[int32, ...]] = (3, 4)) -> int32:
    let (first, ...tail) = values ?? (9,)
    return first
fn main() -> None:
    print(head())
""",
        "3\n",
    )


@pytest.mark.parametrize(("value", "expected"), [("(3, 4)", "3\n"), ("None", "9\n")])
def test_optional_fixed_tuple_parameter_as_variadic_default(tmp_path, value, expected):
    run_asan(
        tmp_path,
        f"""fn head(source: Option[tuple[int32, int32]], value: Option[tuple[int32, ...]] = source) -> int32:
    let (first, ..._) = value ?? (9,)
    return first
fn main() -> None:
    print(head({value}))
""",
        expected,
    )


def test_constructor_spread_preserves_wide_integer(tmp_path):
    run_asan(
        tmp_path,
        """class Box:
    pub value: int64
    fn new(value: int64):
        self.value = value
fn main() -> None:
    let box = Box(...(2147483648,))
    print(box.value)
""",
        "2147483648\n",
    )


@pytest.mark.parametrize(
    ("kind", "value", "check"),
    [
        ("map", "{1: 1}", "value.get(1, 0.0) == 1.0"),
        ("set", "{1}", "value.contains(1.0)"),
    ],
)
def test_call_spread_converts_collection_layout(tmp_path, kind, value, check):
    source_type = "map[int32, int32]" if kind == "map" else "set[int32]"
    target_type = "map[int32, float32]" if kind == "map" else "set[float32]"
    run_asan(
        tmp_path,
        f"""fn check(value: {target_type}) -> bool:
    return {check}
fn main() -> None:
    let source: {source_type} = {value}
    print(check(...(source,)))
""",
        "true\n",
    )


def test_callable_junction_evaluates_mixed_arguments_left_to_right(tmp_path):
    run_asan(
        tmp_path,
        """fn add(left: int32, right: int32) -> int32:
    return left + right
fn first() -> int32:
    print(1)
    return 1
fn rest() -> tuple[int32]:
    print(2)
    return (2,)
fn main() -> None:
    let callbacks = any(add, add)
    print(callbacks(first(), ...rest()))
""",
        "1\n2\nany(3, 3)\n",
    )


def test_chained_method_distributes_spread_from_class_field(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn add(self, value: int32) -> int32:
        return value + 1
class Holder:
    pub counter: Counter
    pub values: tuple[any[int32, int32]]
    fn new(counter: Counter, values: tuple[any[int32, int32]]):
        self.counter = counter
        self.values = values
fn main() -> None:
    let holder = Holder(Counter(), (any(1, 2),))
    print(holder.counter.add(...holder.values))
""",
        "any(2, 3)\n",
    )


def test_call_spread_releases_raw_tuple_with_complex_result(tmp_path):
    run_asan(
        tmp_path,
        """fn make() -> complex:
    return 2i
fn read(value: complex) -> int32:
    return 1
fn main() -> None:
    print(read(...(make(),)))
""",
        "1\n",
    )


def test_builtin_spread_releases_raw_tuple_with_complex_result(tmp_path):
    run_asan(
        tmp_path,
        """fn make() -> complex:
    return 2i
fn main() -> None:
    let result: Result[complex, string] = Ok(...(make(),))
    let expected: Result[complex, string] = Ok(2i)
    print(result == expected)
""",
        "true\n",
    )
