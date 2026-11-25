"""Call spread coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import shutil
import sys

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
    pytest.mark.skipif(
        sys.platform != "linux" or shutil.which("opt") is None, reason="Linux and LLVM opt required for ASan"
    ),
]


def test_call_preserves_borrowed_argument_across_later_spread(tmp_path):
    run_asan(
        tmp_path,
        """let text = `old {1}`
fn change() -> tuple[]:
    text := `new {2}`
    return ()
fn show(value: string) -> None:
    print(value)
    return None
fn main() -> None:
    show(text, ...change())
    print(text)
""",
        "old 1\nnew 2\n",
    )


def test_call_releases_borrowed_argument_when_later_spread_fails(tmp_path):
    run_asan(
        tmp_path,
        """let text = `old {1}`
fn fail() -> Result[tuple[], string]:
    text := `new {2}`
    return Err(`failed {3}`)
fn show(value: string) -> None:
    print(value)
    return None
fn run() -> Result[None, string]:
    show(text, ...(try fail()))
    return Ok(None)
fn main() -> None:
    let result = run()
    let expected: Result[None, string] = Err(`failed {3}`)
    print(result == expected)
    print(text)
""",
        "true\nnew 2\n",
    )


def test_method_preserves_borrowed_argument_across_later_spread(tmp_path):
    run_asan(
        tmp_path,
        """let text = `old {1}`
fn change() -> tuple[]:
    text := `new {2}`
    return ()
class Printer:
    pub fn show(self, value: string) -> None:
        print(value)
        return None
fn main() -> None:
    let printer = Printer()
    printer.show(text, ...change())
    print(text)
""",
        "old 1\nnew 2\n",
    )


def test_method_binds_empty_and_nonempty_spreads(tmp_path):
    run_asan(
        tmp_path,
        """class Printer:
    pub fn show(self, value: string, number: int32) -> None:
        print(value)
        print(number)
        return None
fn main() -> None:
    let printer = Printer()
    let empty = ()
    let values = (`value {1}`, 2)
    printer.show(...empty, ...values, ...empty)
""",
        "value 1\n2\n",
    )


@pytest.mark.parametrize(
    "call", ["let result = counter.add(...values)\n    print(result)", "print(counter.add(...values))"]
)
def test_method_distributes_junction_in_expression(tmp_path, call):
    run_asan(
        tmp_path,
        f"""class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1
fn main() -> None:
    let counter = Counter()
    let values = (any(1, 2),)
    {call}
""",
        "any(2, 3)\n",
    )


def test_function_distributes_junction_from_spread(tmp_path):
    run_asan(
        tmp_path,
        """fn add(amount: int32) -> int32:
    return amount + 1
fn main() -> None:
    let values = (any(1, 2),)
    let result = add(...values)
    print(result)
""",
        "any(2, 3)\n",
    )


def test_method_distributes_junction_from_spread(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1
fn main() -> None:
    let counter = Counter()
    let values = (any(1, 2),)
    let result = counter.add(...values)
    print(result)
""",
        "any(2, 3)\n",
    )


def test_function_spread_distributes_cartesian_product_after_single_evaluation(tmp_path):
    run_asan(
        tmp_path,
        """fn values() -> tuple[any[int32, int32], any[int32, int32]]:
    print(1)
    return (any(1, 2), any(10, 20))
fn add(left: int32, right: int32) -> int32:
    return left + right
fn main() -> None:
    print(add(...values()))
""",
        "1\nany(11, 21, 12, 22)\n",
    )


def test_method_spread_distributes_cartesian_product_and_defaults(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn add(self, left: int32, right: int32, extra: int32 = 3) -> int32:
        return left + right + extra
fn values() -> tuple[any[int32, int32], any[int32, int32]]:
    print(1)
    return (any(1, 2), any(10, 20))
fn main() -> None:
    let counter = Counter()
    print(counter.add(...values()))
""",
        "1\nany(14, 24, 15, 25)\n",
    )


def test_spread_distributes_managed_junction_values(tmp_path):
    run_asan(
        tmp_path,
        """fn values() -> tuple[any[string, string]]:
    return (any(`first {1}`, `second {2}`),)
fn identity(value: string) -> string:
    return value
fn main() -> None:
    print(identity(...values()))
""",
        "any('first 1', 'second 2')\n",
    )


def test_distributed_spread_releases_junction_when_later_argument_fails(tmp_path):
    run_asan(
        tmp_path,
        """fn values() -> tuple[any[string, string]]:
    return (any(`first {1}`, `second {2}`),)
fn fail() -> Result[int32, string]:
    return Err(`failed {3}`)
fn choose(value: string, number: int32) -> string:
    return value
fn run() -> Result[None, string]:
    let result = choose(...values(), try fail())
    return Ok(None)
fn main() -> None:
    let result = run()
    let expected: Result[None, string] = Err(`failed {3}`)
    print(result == expected)
""",
        "true\n",
    )


def test_junction_receiver_distributes_spread_argument(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn add(self, value: int32) -> int32:
        return value + 1
fn main() -> None:
    let counters = any(Counter(), Counter())
    let values = (any(1, 2),)
    print(counters.add(...values))
""",
        "any(2, 3, 2, 3)\n",
    )


def test_nested_junction_receiver_accepts_empty_spread(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1
fn empty() -> tuple[]:
    print(7)
    return ()
fn main() -> None:
    let values = any(all(Counter()))
    print(values.current(...empty()))
""",
        "7\nany(all(1))\n",
    )


def test_nested_junction_receiver_distributes_spread(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn add(self, value: int32) -> int32:
        return value + 1
fn main() -> None:
    let counters = any(all(Counter()))
    let values = (any(1, 2),)
    print(counters.add(...values))
""",
        "any(all(2), all(3))\n",
    )


def test_distributed_spread_with_none_argument(tmp_path):
    run_asan(
        tmp_path,
        """fn show(value: int32, empty: None) -> int32:
    return value
fn main() -> None:
    print(show(...(any(1, 2), None)))
""",
        "any(1, 2)\n",
    )


def test_distributed_method_spread_with_none_argument(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn show(self, value: int32, empty: None) -> int32:
        return value
fn main() -> None:
    let counter = Counter()
    print(counter.show(...(any(1, 2), None)))
""",
        "any(1, 2)\n",
    )


def test_distributed_callable_spread_with_none_argument(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let show: Callable[int32, None, int32] = lambda value: int32, empty: None -> int32 => value
    print(show(...(any(1, 2), None)))
""",
        "any(1, 2)\n",
    )


def test_spread_distributes_nested_junction_modes(tmp_path):
    run_asan(
        tmp_path,
        """fn add(value: int32) -> int32:
    return value + 1
fn main() -> None:
    let values = (any(all(1, 2), all(3, 4)),)
    print(add(...values))
""",
        "any(all(2, 3), all(4, 5))\n",
    )


def test_spread_collapses_boolean_junction_for_boolean_parameter(tmp_path):
    run_asan(
        tmp_path,
        """fn check(value: bool) -> bool:
    return value
fn main() -> None:
    let values = (any(false, true),)
    print(check(...values))
""",
        "true\n",
    )


def test_spread_coerces_integer_argument_to_parameter_type(tmp_path):
    run_asan(
        tmp_path,
        """fn widen(value: int64) -> int64:
    return value
fn main() -> None:
    let values = (42,)
    print(widen(...values))
""",
        "42\n",
    )


def test_spread_wraps_value_for_optional_parameter(tmp_path):
    run_asan(
        tmp_path,
        """fn value_or_zero(value: Option[int32]) -> int32:
    return value ?? 0
fn main() -> None:
    let values = (42,)
    print(value_or_zero(...values))
""",
        "42\n",
    )


def test_spread_converts_fixed_tuple_to_variadic_parameter(tmp_path):
    run_asan(
        tmp_path,
        """fn head(values: tuple[int64, ...]) -> int64:
    let (first, ...tail) = values
    return first
fn main() -> None:
    let values: tuple[int32, int32] = (3, 4)
    print(head(...(values,)))
""",
        "3\n",
    )


def test_spread_retypes_junction_for_parameter(tmp_path):
    run_asan(
        tmp_path,
        """fn increment(values: any[int64, int64]) -> any[int64, int64]:
    let one: int64 = 1
    return values + one
fn main() -> None:
    let values = (any(1, 2),)
    print(increment(...values))
""",
        "any(2, 3)\n",
    )


def test_distributed_spread_with_named_argument(tmp_path):
    run_asan(
        tmp_path,
        """fn add(left: int32, right: int32) -> int32:
    return left + right
fn main() -> None:
    let values = (any(1, 2),)
    print(add(...values, right=10))
""",
        "any(11, 12)\n",
    )


def test_distributed_spread_collapses_other_boolean_junction(tmp_path):
    run_asan(
        tmp_path,
        """fn choose(value: int32, enabled: bool) -> int32:
    if enabled:
        return value
    return 0
fn main() -> None:
    let values = (any(1, 2), any(false, true))
    print(choose(...values))
""",
        "any(1, 2)\n",
    )


def test_generic_function_distributes_junction_from_spread(tmp_path):
    run_asan(
        tmp_path,
        """fn identity[T](value: T) -> T:
    return value
fn main() -> None:
    let values = (any(1, 2),)
    print(identity[int32](...values))
""",
        "any(1, 2)\n",
    )


def test_spread_passes_whole_junction_to_junction_parameter(tmp_path):
    run_asan(
        tmp_path,
        """fn identity(value: any[int32, int32]) -> any[int32, int32]:
    return value
fn main() -> None:
    let values = (any(1, 2),)
    print(identity(...values))
""",
        "any(1, 2)\n",
    )


def test_distributed_call_releases_earlier_borrowed_value_on_error(tmp_path):
    run_asan(
        tmp_path,
        """let text = `old {1}`
fn fail() -> Result[int32, string]:
    text := `new {2}`
    return Err(`failure {3}`)
fn choose(value: string, choice: int32, unused: int32) -> string:
    return value
fn run() -> Result[None, string]:
    let values = (any(1, 2),)
    let result = choose(text, ...values, try fail())
    return Ok(None)
fn main() -> None:
    let result = run()
    let expected: Result[None, string] = Err(`failure {3}`)
    print(result == expected)
    print(text)
""",
        "true\nnew 2\n",
    )


def test_constructor_distributes_junction_from_spread(tmp_path):
    run_asan(
        tmp_path,
        """class Box:
    pub value: int32
    fn new(value: int32):
        self.value = value
fn main() -> None:
    let values = (any(1, 2),)
    let boxes = Box(...values)
    print(boxes.value)
""",
        "any(1, 2)\n",
    )


def test_callable_distributes_junction_from_spread(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let add: Callable[int32, int32] = lambda value: int32 -> int32 => value + 1
    let values = (any(1, 2),)
    print(add(...values))
""",
        "any(2, 3)\n",
    )


def test_captured_callable_distributes_junction_from_spread(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let suffix = `end {1}`
    let show: Callable[string, string] = lambda value: string -> string => suffix
    let values = (any(`first {2}`, `second {3}`),)
    print(show(...values))
""",
        "any('end 1', 'end 1')\n",
    )


def test_global_callable_distributes_junction_from_spread(tmp_path):
    run_asan(
        tmp_path,
        """let add: Callable[int32, int32] = lambda value: int32 -> int32 => value + 1
fn main() -> None:
    let values = (any(1, 2),)
    print(add(...values))
""",
        "any(2, 3)\n",
    )


def test_closure_calls_captured_callable_with_distributed_spread(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let add: Callable[int32, int32] = lambda value: int32 -> int32 => value + 1
    fn run() -> None:
        let values = (any(1, 2),)
        print(add(...values))
        return None
    run()
""",
        "any(2, 3)\n",
    )


def test_imported_function_distributes_junction_from_spread(tmp_path):
    (tmp_path / "helpers.sl").write_text("""export fn add(value: int32) -> int32:
    return value + 1
export fn values() -> tuple[any[int32, int32]]:
    return (any(1, 2),)
""")
    run_asan(
        tmp_path,
        """from helpers import add as increment, values as read
fn main() -> None:
    print(increment(...read()))
""",
        "any(2, 3)\n",
    )


def test_spread_distributes_none_returning_function(tmp_path):
    run_asan(
        tmp_path,
        """fn show(value: int32) -> None:
    print(value)
    return None
fn main() -> None:
    let values = (any(1, 2),)
    show(...values)
""",
        "1\n2\n",
    )


def test_junction_spread_from_record_field_in_nested_call(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    values: tuple[any[int32, int32]]
fn add(value: int32) -> int32:
    return value + 1
fn main() -> None:
    let box = Box { values: (any(1, 2),) }
    print(add(...box.values))
""",
        "any(2, 3)\n",
    )


def test_temporary_receiver_distributes_junction_spread(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn add(self, value: int32) -> int32:
        return value + 1
fn make() -> Counter:
    print(1)
    return Counter()
fn main() -> None:
    let values = (any(1, 2),)
    print(make().add(...values))
""",
        "1\nany(2, 3)\n",
    )


def test_temporary_distributed_receiver_is_released_on_argument_error(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn add(self, value: int32, other: int32) -> int32:
        return value + other
fn make() -> Counter:
    return Counter()
fn fail() -> Result[int32, string]:
    return Err(`failure {1}`)
fn run() -> Result[None, string]:
    let values = (any(1, 2),)
    let result = make().add(...values, try fail())
    return Ok(None)
fn main() -> None:
    let result = run()
    let expected: Result[None, string] = Err(`failure {1}`)
    print(result == expected)
""",
        "true\n",
    )


def test_spread_wraps_managed_value_for_optional_parameter(tmp_path):
    run_asan(
        tmp_path,
        """fn get(value: Option[string]) -> string:
    return value ?? 'missing'
fn main() -> None:
    let values = (`text {1}`,)
    print(get(...values))
""",
        "text 1\n",
    )


def test_coerced_spread_argument_is_released_if_later_argument_fails(tmp_path):
    run_asan(
        tmp_path,
        """fn fail() -> Result[int32, string]:
    return Err(`failure {1}`)
fn use(value: Option[string], other: int32) -> None:
    return None
fn run() -> Result[None, string]:
    use(...(`text {2}`,), try fail())
    return Ok(None)
fn main() -> None:
    let result = run()
    let expected: Result[None, string] = Err(`failure {1}`)
    print(result == expected)
""",
        "true\n",
    )


def test_distributed_spread_coerces_managed_optional_argument(tmp_path):
    run_asan(
        tmp_path,
        """fn choose(choice: int32, value: Option[string]) -> string:
    return value ?? 'missing'
fn main() -> None:
    let values = (any(1, 2), `text {3}`)
    print(choose(...values))
""",
        "any('text 3', 'text 3')\n",
    )


def test_class_field_receiver_distributes_junction_spread(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn add(self, value: int32) -> int32:
        return value + 1
class Holder:
    pub counter: Counter = Counter()
fn main() -> None:
    let holder = Holder()
    let values = (any(1, 2),)
    print(holder.counter.add(...values))
""",
        "any(2, 3)\n",
    )


def test_field_receiver_distributes_junction_tuple_from_record_field(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn add(self, value: int32) -> int32:
        return value + 1
class Holder:
    pub counter: Counter = Counter()
record Box:
    values: tuple[any[int32, int32]]
fn main() -> None:
    let holder = Holder()
    let box = Box { values: (any(1, 2),) }
    print(holder.counter.add(...box.values))
""",
        "any(2, 3)\n",
    )


def test_class_field_receiver_is_frozen_before_spread_evaluation(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub value: int32
    fn new(value: int32):
        self.value = value
    pub fn add(self, amount: int32) -> int32:
        return self.value + amount
class Holder:
    pub counter: Counter
    fn new(counter: Counter):
        self.counter = counter
let holder = Holder(Counter(10))
fn values() -> tuple[any[int32, int32]]:
    holder := Holder(Counter(100))
    return (any(1, 2),)
fn main() -> None:
    print(holder.counter.add(...values()))
""",
        "any(11, 12)\n",
    )


def test_method_receiver_survives_reassignment_during_spread(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub value: int32
    fn new(value: int32):
        self.value = value
    pub fn add(self, amount: int32) -> int32:
        return self.value + amount
let counter = Counter(10)
fn values() -> tuple[int32]:
    counter := Counter(100)
    return (1,)
fn main() -> None:
    print(counter.add(...values()))
""",
        "11\n",
    )


def test_protocol_receiver_survives_reassignment_during_spread(tmp_path):
    run_asan(
        tmp_path,
        """protocol Adder:
    fn add(self, amount: int32) -> int32
class Counter:
    pub value: int32
    fn new(value: int32):
        self.value = value
    pub fn add(self, amount: int32) -> int32:
        return self.value + amount
let counter: Adder = Counter(10)
fn values() -> tuple[int32]:
    counter := Counter(100)
    return (1,)
fn main() -> None:
    print(counter.add(...values()))
""",
        "11\n",
    )


def test_temporary_field_receiver_distributes_junction_spread(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn add(self, value: int32) -> int32:
        return value + 1
class Holder:
    pub counter: Counter = Counter()
fn make() -> Holder:
    return Holder()
fn main() -> None:
    let values = (any(1, 2),)
    print(make().counter.add(...values))
""",
        "any(2, 3)\n",
    )


def test_nested_call_distributes_ternary_tuple_spread(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn add(self, value: int32) -> int32:
        return value + 1
fn run(counter: Counter, flag: bool) -> None:
    let first = (any(1, 2),)
    let second = (any(3, 4),)
    print(counter.add(...(flag ? first : second)))
    return None
fn main() -> None:
    run(Counter(), true)
    run(Counter(), false)
""",
        "any(2, 3)\nany(4, 5)\n",
    )


def test_implicit_constructor_evaluates_empty_spreads(tmp_path):
    run_asan(
        tmp_path,
        """class Box:
    pub value: int32 = 42
fn empty(value: int32) -> tuple[]:
    print(value)
    return ()
fn main() -> None:
    let box = Box(...empty(1), ...empty(2))
    print(box.value)
""",
        "1\n2\n42\n",
    )


def test_super_evaluates_spread_before_parent_constructor(tmp_path):
    run_asan(
        tmp_path,
        """class Parent:
    pub value: int32
    fn new(value: int32):
        self.value = value
class Child(Parent):
    pub own: int32
    fn new(value: int32, own: int32):
        super(...empty(), ...(value,))
        self.own = own
fn empty() -> tuple[]:
    print(1)
    return ()
fn main() -> None:
    let child = Child(40, 2)
    print(child.value + child.own)
""",
        "1\n42\n",
    )


def test_imported_implicit_constructor_evaluates_empty_spread(tmp_path):
    (tmp_path / "helpers.sl").write_text("""export class Box:
    pub value: int32 = 42
""")
    run_asan(
        tmp_path,
        """import helpers
fn empty() -> tuple[]:
    print(1)
    return ()
fn main() -> None:
    let box = helpers.Box(...empty())
    print(box.value)
""",
        "1\n42\n",
    )


@pytest.mark.parametrize("call", ["consume(...(values := (`new {2}`,)))", "print(...(values := (`new {2}`,)))"])
def test_spread_assignment_keeps_destination_owned(tmp_path, call):
    expected = "new 2\nnew 2\n" if call.startswith("print") else "new 2\n"
    run_asan(
        tmp_path,
        f"""fn consume(value: string) -> None:
    return None
fn main() -> None:
    let values = (`old {{1}}`,)
    {call}
    let (value,) = values
    print(value)
""",
        expected,
    )
