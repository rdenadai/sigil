from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_prints_heterogeneous_and_nested_junctions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let mixed: any[int32, string] = any(1, 'x')
    let nested: any[all[int32], int32] = any(all(1, 2), 3)
    let empty: any[int32] = any()
    print(mixed)
    print(nested)
    print(empty)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 'x')\nany(all(1, 2), 3)\nany()\n"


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
def test_native_compiler_preserves_scalar_method_nested_argument_modes(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Adder:
    fn add(self, amount: int32) -> int32

class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1

fn main() -> None:
    let counter: Adder = Counter()
    print(counter.add(any(all(1, 2), all(3, 4))))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(2, 3), all(4, 5))\n"


@E2E_SKIP
def test_native_compiler_preserves_nested_shape_with_two_distributed_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32) -> int32:
    return left + right

fn main() -> None:
    let left: any[all[int32]] = any(all(1, 2), all(3, 4))
    let right: any[int32] = any(10, 20)
    print(add(left, right))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(11, 12), all(21, 22), all(13, 14), all(23, 24))\n"


@E2E_SKIP
def test_native_compiler_preserves_modes_from_both_nested_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32) -> int32:
    return left + right

fn main() -> None:
    let left: any[all[int32]] = any(all(1, 2))
    let right: all[any[int32]] = all(any(10, 20))
    print(add(left, right))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(11, 21, 12, 22))\n"


@E2E_SKIP
def test_native_compiler_preserves_nested_method_argument_mode_on_junction_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1

fn main() -> None:
    let counters: any[Counter] = any(Counter())
    print(counters.add(all(1, 2)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(2, 3))\n"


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
def test_native_compiler_reads_scalar_field_after_chained_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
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
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


@E2E_SKIP
def test_native_compiler_cleans_scalar_temporary_receiver_only_in_taken_branch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    pub value: int32 = 7

fn main() -> None:
    let value: int32 = false ? Box().value : 0
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n"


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
def test_native_compiler_indexes_junction_with_uppercase_identifier(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let Count: int32 = 0
    let values: any[int32] = any(1, 2)
    print(values[Count])
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\n"


@E2E_SKIP
def test_native_compiler_indexes_projected_junction_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Item:
    pub value: int32

    fn new(value: int32) -> Item:
        self.value = value
        return self

fn main() -> None:
    let items: any[Item] = any(Item(1), Item(2))
    let Count: int32 = 1
    print(items.value[Count])
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2)\n"


@E2E_SKIP
def test_native_compiler_distributes_method_on_global_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1

let global_counter: Counter = Counter()

fn main() -> None:
    print(global_counter.add(any(1, 2)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2, 3)\n"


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


@E2E_SKIP
def test_native_compiler_orders_named_callable_junction_products_by_source(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn combine(left: int32, right: int32) -> int32:
    return left * 10 + right

fn main() -> None:
    let actions = any(combine)
    print(actions(right=any(3, 4), left=any(1, 2)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(13, 23, 14, 24)\n"


@E2E_SKIP
def test_native_compiler_binds_heterogeneous_named_callable_junction_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn pick(left: int32, right: string) -> string:
    return right

fn main() -> None:
    let actions = any(pick)
    print(actions(right=any('a', 'b'), left=any(1, 2)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any('a', 'a', 'b', 'b')\n"


@E2E_SKIP
def test_native_compiler_calls_callable_junction_returning_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn wrap(value: int32) -> all[int32]:
    return all(value)

fn main() -> None:
    let operation: Callable[int32, all[int32]] = wrap
    let actions: any[Callable[int32, all[int32]]] = any(operation)
    print(actions(1))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(1))\n"


@E2E_SKIP
def test_native_compiler_uses_unique_nested_type_for_empty_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let nested: any[all[int32], int32] = any(all(), 1)
    print(nested)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(), 1)\n"


@E2E_SKIP
def test_native_compiler_indexes_junction_with_identifier(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2)
    let i: int32 = 1
    print(values[i])
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2)\n"


@E2E_SKIP
def test_native_compiler_indexes_junction_with_call_containing_comma(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn choose(first: int32, second: int32) -> int32:
    return first

fn main() -> None:
    let values: any[int32] = any(1, 2)
    print(values[choose(0, 1)])
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\n"


@E2E_SKIP
def test_native_compiler_indexes_junction_with_integer_cast(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2)
    print(values[int32(0)])
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\n"


@E2E_SKIP
def test_native_compiler_calls_indexed_callable_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn double(value: int32) -> int32:
    return value * 2

fn main() -> None:
    let actions: any[Callable[int32, int32]] = any(increment, double)
    print(actions[0](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
@pytest.mark.parametrize("index", ["i", "choose(0, 1)"])
def test_native_compiler_calls_indexed_callable_junction_with_expression(tmp_path: Path, index: str) -> None:
    result = run_program(
        tmp_path,
        f"""fn choose(first: int32, second: int32) -> int32:
    return first

fn increment(value: int32) -> int32:
    return value + 1

fn double(value: int32) -> int32:
    return value * 2

fn main() -> None:
    let i: int32 = 0
    let actions: any[Callable[int32, int32]] = any(increment, double)
    print(actions[{index}](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
def test_native_compiler_calls_indexed_callable_junction_with_cast_index(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let actions: any[Callable[int32, int32]] = any(increment)
    print(actions[int32(0)](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
@pytest.mark.parametrize("receiver,index", [("box", "i"), ("box", "int32(0)"), ("Box()", "int32(0)")])
def test_native_compiler_calls_indexed_callable_junction_field(tmp_path: Path, receiver: str, index: str) -> None:
    result = run_program(
        tmp_path,
        f"""fn increment(value: int32) -> int32:
    return value + 1

class Box:
    pub actions: any[Callable[int32, int32]] = any(increment)

fn main() -> None:
    let box = Box()
    let i: int32 = 0
    print({receiver}.actions[{index}](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
def test_native_compiler_calls_indexed_callable_junction_protocol_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

protocol HasActions:
    actions: any[Callable[int32, int32]]

class Box:
    pub actions: any[Callable[int32, int32]] = any(increment)

fn main() -> None:
    let box: HasActions = Box()
    let i: int32 = 0
    print(box.actions[i](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
def test_native_compiler_calls_indexed_callable_junction_generic_protocol_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

protocol HasActions[T]:
    actions: T

class Box:
    pub actions: any[Callable[int32, int32]] = any(increment)

fn main() -> None:
    let box: HasActions[any[Callable[int32, int32]]] = Box()
    let i: int32 = 0
    print(box.actions[i](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
def test_native_compiler_calls_indexed_callable_junction_record_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

record Box:
    actions: any[Callable[int32, int32]]

fn main() -> None:
    let box = Box { actions: any(increment) }
    let i: int32 = 0
    print(box.actions[i](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
def test_native_compiler_calls_indexed_callable_junction_in_generic_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

class Box[T]:
    pub actions: T

    fn new(actions: T) -> Box[T]:
        self.actions = actions
        return self

fn main() -> None:
    let box = Box[any[Callable[int32, int32]]](any(increment))
    let i: int32 = 0
    print(box.actions[i](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
def test_native_compiler_preserves_user_binding_named_like_indexed_callable_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let __junction_index_call: int32 = 7
    let actions: any[Callable[int32, int32]] = any(increment)
    print(actions[0](__junction_index_call))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(8)\n"


@E2E_SKIP
def test_native_compiler_uses_declared_junction_type_in_ternary_branches(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = true ? any() : any(1)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any()\n"


@E2E_SKIP
def test_native_compiler_distributes_complex_junction_comparisons(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[complex] = any(complex(1.0, 0.0), complex(2.0, 0.0))
    let matches: any[bool] = values == complex(1.0, 0.0)
    print(matches)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false)\n"


@E2E_SKIP
def test_native_compiler_distributes_option_complex_junction_comparisons(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let first: Option[complex] = complex(1.0, 0.0)
    let second: Option[complex] = complex(2.0, 0.0)
    let values: any[Option[complex]] = any(first, second)
    let matches: any[bool] = values == first
    print(matches)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false)\n"


@E2E_SKIP
def test_native_compiler_prints_scalar_result_from_junction_call(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn pair(values: any[int32]) -> tuple[int32, int32]:
    return (1, 2)

fn main() -> None:
    let values: any[int32] = any(7)
    print(pair(values))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "[1, 2]\n"


@E2E_SKIP
def test_native_compiler_prints_and_distributes_complex_junction_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[complex] = any(complex(1.0, 0.0), complex(2.0, 0.0), complex(3.0, -4.0))
    print(values)
    print(-values)
    print(values + any(complex(10.0, 0.0), complex(20.0, 0.0)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "any(1+0i, 2+0i, 3-4i)\nany(-1+0i, -2+0i, -3+4i)\nany(11+0i, 21+0i, 12+0i, 22+0i, 13-4i, 23-4i)\n"
    )


@E2E_SKIP
def test_native_compiler_returns_junction_values_from_annotated_functions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn values() -> any[int32]:
    return any(1, 2)

fn empty() -> any[int32]:
    return any()

fn main() -> None:
    print(values())
    print(empty())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany()\n"


@E2E_SKIP
def test_native_compiler_distributes_operators_and_collapses_boolean_results(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2)
    let sums: any[int32] = values + 10
    let pairs: any[int32] = any(1, 2) + any(10, 20)
    let found: bool = values > 1
    let all_positive: bool = all(1, 2) > 0
    let every: all[bool] = all(true, true)
    let empty_any: any[bool] = any()
    let empty_all: all[bool] = all()
    let any_empty: bool = empty_any
    let all_empty: bool = empty_all
    print(sums)
    print(pairs)
    print(found)
    print(all_positive)
    print(every)
    print(any_empty)
    print(all_empty)
    if any(true, false):
        print('any condition')
    if all(true, true):
        print('all condition')
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "any(11, 12)\nany(11, 21, 12, 22)\ntrue\ntrue\nall(true, true)\nfalse\ntrue\nany condition\nall condition\n"
    )


@E2E_SKIP
def test_native_compiler_collapses_boolean_junctions_in_variables_and_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn accept(flag: bool) -> bool:
    return flag

fn main() -> None:
    let selected: bool = any(false, true)
    print(selected)
    print(accept(all(true, false)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\nfalse\n"


@E2E_SKIP
def test_native_compiler_collapses_nested_boolean_junctions_per_mode(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let outer_any: any[all[bool]] = any(all(true, false), all(true, true))
    let outer_all: all[any[bool]] = all(any(false, false), any(false, true))
    let first: bool = outer_any
    let second: bool = outer_all
    print(first)
    print(second)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\nfalse\n"


@E2E_SKIP
def test_native_compiler_collapses_boolean_junctions_in_function_returns(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn positive(values: any[int32]) -> bool:
    return values > 0

fn main() -> None:
    print(positive(any(1, -2)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_collapses_boolean_junctions_in_assertions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    assert any(false, true)
    assert all(true, true)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr


@E2E_SKIP
def test_native_compiler_distributes_unary_operators(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2)
    let negative: any[int32] = -values
    let complemented: any[int32] = ~values
    let flags: all[bool] = all(true, false)
    let inverted: all[bool] = not flags
    print(negative)
    print(complemented)
    print(inverted)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(-1, -2)\nany(-2, -3)\nall(false, true)\n"


@E2E_SKIP
def test_native_compiler_distributes_logical_operators(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let left: any[bool] = any(true, false)
    let right: any[bool] = any(false, true)
    let conjunction: any[bool] = left and right
    let disjunction: all[bool] = all(false, true) or all(true, false)
    print(conjunction)
    print(disjunction)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(false, true, false, false)\nall(true, false, true, true)\n"


@E2E_SKIP
def test_native_compiler_evaluates_junction_logical_operands_once_without_short_circuit(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let evaluations: int32 = 0

fn flags() -> any[bool]:
    evaluations := evaluations + 1
    return any(true, false)

fn main() -> None:
    let falses: any[bool] = any(false)
    print(falses and flags())
    let trues: all[bool] = all(true)
    print(trues or flags())
    print(evaluations)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(false, false)\nall(true, true)\n2\n"


@E2E_SKIP
def test_native_compiler_filters_flat_junctions_in_if_branches(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, -2, 3)
    if values > 0:
        print(values)

    let requirements: all[int32] = all(1, -2, 3)
    if requirements > 0:
        print(requirements)
    else:
        print(requirements)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 3)\nall(-2)\nany(1, -2, 3)\n"


@E2E_SKIP
def test_native_compiler_iterates_junctions_as_single_member_views(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2, 3)
    for value in values:
        print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\nany(2)\nany(3)\n"


@E2E_SKIP
def test_native_compiler_iterates_junction_expression_results(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    for value in any(1, 2) + any(10, 20):
        print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11)\nany(21)\nany(12)\nany(22)\n"


@E2E_SKIP
def test_native_compiler_indexes_junctions_to_single_member_views(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, -2, 3)
    print(values[1])
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(-2)\n"


@E2E_SKIP
def test_native_compiler_rejects_out_of_range_junction_indices(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[int32] = any(1, 2)
    print(values[2])
""",
        capture_native_output=True,
    )

    assert (tmp_path / "build" / "program").is_file(), result.stderr
    assert result.returncode != 0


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


@E2E_SKIP
def test_native_compiler_distributes_calls_over_junction_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let values: any[int32] = any(1, 2)
    let incremented: any[int32] = increment(values)
    print(incremented)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2, 3)\n"


@E2E_SKIP
def test_native_compiler_coerces_junction_members_to_function_parameters(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let values: any[int32] = increment(any(byte(1), 2))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2, 3)\n"


@E2E_SKIP
def test_native_compiler_coerces_members_to_annotated_junction_types(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let values: any[int32] = any(byte(1), 2)
    let incremented: any[int32] = increment(values)
    print(values)
    print(incremented)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany(2, 3)\n"


@E2E_SKIP
def test_native_compiler_uses_cartesian_product_for_multiple_call_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32) -> int32:
    return left + right

fn main() -> None:
    let values: any[int32] = add(any(1, 2), any(10, 20))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 21, 12, 22)\n"


@E2E_SKIP
def test_native_compiler_releases_managed_scalar_call_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn suffix(value: int32) -> string:
    return `v={value}`

fn measure(value: int32, suffix: string) -> int32:
    return value + len(suffix)

fn main() -> None:
    let values: any[int32] = measure(any(1, 2), suffix(5))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(4, 5)\n"


@E2E_SKIP
def test_native_compiler_distributes_calls_with_void_returns(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn show(value: int32) -> None:
    print(value)
    return None

fn main() -> None:
    show(any(1, 2))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n"


@E2E_SKIP
def test_native_compiler_preserves_named_argument_evaluation_order(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn mark(value: int32) -> int32:
    print(value)
    return value

fn combine(left: int32, right: int32) -> int32:
    return left + right

fn main() -> None:
    let values: any[int32] = combine(right=any(mark(10), mark(20)), left=mark(1))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "10\n20\n1\nany(11, 21)\n"


@E2E_SKIP
def test_native_compiler_orders_call_products_by_source_argument_order(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn combine(left: int32, right: int32) -> int32:
    return left + right

fn main() -> None:
    let values: any[int32] = combine(right=any(10, 20), left=any(1, 2))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 12, 21, 22)\n"


@E2E_SKIP
def test_native_compiler_distributes_member_calls_over_junction_receivers(tmp_path: Path) -> None:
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
    let values: any[int32] = counters.current()
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_dispatches_methods_on_temporary_junctions(tmp_path: Path) -> None:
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
    let values: any[int32] = any(Counter(1), Counter(2)).current()
    print(values)
    print(any(Counter(3), Counter(4))[1].current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany(4)\n"


@E2E_SKIP
def test_native_compiler_dispatches_methods_on_junction_returning_calls(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

fn make_counters() -> any[Counter]:
    return any(Counter(1), Counter(2))

fn main() -> None:
    let values: any[int32] = make_counters().current()
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_preserves_virtual_dispatch_for_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn value(self) -> int32:
        return 1

class Derived(Base):
    override pub fn value(self) -> int32:
        return 2

fn main() -> None:
    let values: any[Base] = any(Derived())
    print(values.value())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2)\n"


@E2E_SKIP
def test_native_compiler_reads_fields_from_junction_receivers(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

fn main() -> None:
    let counters: any[Counter] = any(Counter(1), Counter(2))
    let values: any[int32] = counters.value
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_reads_record_fields_from_junction_receivers(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Person:
    name: string

fn main() -> None:
    let people: any[Person] = any(Person { name: 'Ana' }, Person { name: 'Bia' })
    let names: any[string] = people.name
    print(names)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any('Ana', 'Bia')\n"


@E2E_SKIP
def test_native_compiler_keeps_managed_junction_field_results_alive(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Person:
    name: string

fn main() -> None:
    let names: any[string] = any()
    if true:
        let people: any[Person] = any(Person { name: 'Ana' }, Person { name: 'Bia' })
        names := people.name
    print(names)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any('Ana', 'Bia')\n"


@E2E_SKIP
def test_native_compiler_reads_generic_record_fields_from_junction_receivers(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Box[T]:
    value: T

fn main() -> None:
    let boxes: any[Box[int32]] = any(Box { value: 1 }, Box { value: 2 })
    let values: any[int32] = boxes.value
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_reads_nested_record_fields_from_junction_receivers(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Address:
    city: string

record Person:
    address: Address

fn main() -> None:
    let people: any[Person] = any(Person { address: Address { city: 'Oslo' } }, Person { address: Address { city: 'Lima' } })
    let cities: any[string] = people.address.city
    print(cities)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any('Oslo', 'Lima')\n"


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


@pytest.mark.parametrize(
    "value",
    (
        "byte(5)",
        "int8(5)",
        "int32(5)",
        "int64(5)",
        "float32(5.0)",
        "float64(5.0)",
        "complex(5.0, 0.0)",
    ),
)
@E2E_SKIP
def test_native_compiler_coerces_junction_field_values_to_complex(tmp_path: Path, value: str) -> None:
    result = run_program(
        tmp_path,
        f"""class Box:
    value: complex = complex(0.0, 0.0)

    pub fn is_five(self) -> bool:
        return self.value == complex(5.0, 0.0)

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    boxes.value := {value}
    print(boxes.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, true)\n"


@E2E_SKIP
def test_native_compiler_preserves_complex_fields_after_junction_read(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: complex = complex(5.0, 0.0)

    pub fn is_five(self) -> bool:
        return self.value == complex(5.0, 0.0)

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    let copied: any[complex] = boxes.value
    print(copied)
    print(boxes.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(5+0i, 5+0i)\nany(true, true)\n"


@E2E_SKIP
def test_native_compiler_keeps_complex_junction_field_alive_after_writer_returns(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: complex = complex(0.0, 0.0)

    pub fn is_five(self) -> bool:
        return self.value == complex(5.0, 0.0)

fn write_value(boxes: any[Box]) -> int32:
    boxes.value := int32(5)
    return 0

fn make_boxes() -> any[Box]:
    let boxes: any[Box] = any(Box(), Box())
    write_value(boxes)
    return boxes

fn main() -> None:
    let boxes: any[Box] = make_boxes()
    print(boxes.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, true)\n"


@E2E_SKIP
def test_native_compiler_keeps_default_complex_class_field_alive(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: complex = complex(5.0, 0.0)

    pub fn is_five(self) -> bool:
        return self.value == complex(5.0, 0.0)

fn make_box() -> Box:
    return Box()

fn main() -> None:
    let boxes: any[Box] = any(make_box(), make_box())
    print(boxes.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, true)\n"


@pytest.mark.parametrize(("flag", "expected"), (("true", "true"), ("false", "false")))
@E2E_SKIP
def test_native_compiler_cleans_only_selected_complex_ternary_value(tmp_path: Path, flag: str, expected: str) -> None:
    result = run_program(
        tmp_path,
        f"""class Box:
    value: complex = complex(0.0, 0.0)

fn main() -> None:
    let first: Box = Box()
    let second: Box = Box()
    first.value := complex(5.0, 0.0)
    second.value := complex(9.0, 0.0)
    let selected: complex = {flag} ? first.value : second.value
    print(selected == complex(5.0, 0.0))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{expected}\n"


@E2E_SKIP
def test_native_compiler_keeps_explicit_constructor_complex_field_alive(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: complex = complex(0.0, 0.0)

    fn new() -> Box:
        self.value := complex(5.0, 0.0)
        return self

    pub fn is_five(self) -> bool:
        return self.value == complex(5.0, 0.0)

fn make_box() -> Box:
    return Box()

fn main() -> None:
    let boxes: any[Box] = any(make_box(), make_box())
    print(boxes.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, true)\n"


@pytest.mark.parametrize(
    "value",
    (
        "byte(5)",
        "int8(5)",
        "int32(5)",
        "int64(5)",
        "float32(5.0)",
        "float64(5.0)",
        "complex(5.0, 0.0)",
    ),
)
@E2E_SKIP
def test_native_compiler_keeps_assigned_complex_class_field_alive(tmp_path: Path, value: str) -> None:
    result = run_program(
        tmp_path,
        f"""class Box:
    value: complex = complex(0.0, 0.0)

    pub fn is_five(self) -> bool:
        return self.value == complex(5.0, 0.0)

fn write_value(box: Box) -> int32:
    box.value := {value}
    return 0

fn main() -> None:
    let box: Box = Box()
    write_value(box)
    print(box.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_preserves_complex_field_assignment_result(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: complex = complex(5.0, 0.0)

fn main() -> None:
    let box: Box = Box()
    let assigned: complex = (box.value := box.value)
    box.value := complex(9.0, 0.0)
    print(assigned == complex(5.0, 0.0))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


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
def test_native_compiler_keeps_option_complex_junction_field_alive(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: Option[complex]

    pub fn is_five(self) -> bool:
        let expected: Option[complex] = complex(5.0, 0.0)
        return self.value == expected

fn write_value(boxes: any[Box]) -> int32:
    boxes.value := int32(5)
    return 0

fn make_boxes() -> any[Box]:
    let boxes: any[Box] = any(Box(), Box())
    write_value(boxes)
    return boxes

fn main() -> None:
    let boxes: any[Box] = make_boxes()
    print(boxes.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, true)\n"


@E2E_SKIP
def test_native_compiler_keeps_assigned_option_complex_field_alive(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: Option[complex]

    pub fn is_five(self) -> bool:
        let expected: Option[complex] = complex(5.0, 0.0)
        return self.value == expected

fn write_value(box: Box) -> int32:
    box.value := int32(5)
    return 0

fn main() -> None:
    let box: Box = Box()
    write_value(box)
    print(box.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_returns_owned_complex_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make_value() -> complex:
    let value: complex = complex(5.0, 0.0)
    return value

fn main() -> None:
    let value: complex = make_value()
    print(value == complex(5.0, 0.0))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_returns_owned_option_complex_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make_value() -> Option[complex]:
    let value: Option[complex] = complex(5.0, 0.0)
    return value

fn main() -> None:
    let value: Option[complex] = make_value()
    let expected: Option[complex] = complex(5.0, 0.0)
    print(value == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_preserves_complex_return_through_finally(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: complex = complex(5.0, 0.0)

fn make_complex() -> complex:
    return complex(5.0, 0.0)

fn make_value() -> Result[complex, string]:
    try:
        return Ok(make_complex())
    finally:
        print('finally')

fn main() -> None:
    let value: Result[complex, string] = make_value()
    let expected: Result[complex, string] = Ok(complex(5.0, 0.0))
    print(value == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\ntrue\n"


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
    return value + len(name)

fn main() -> None:
    let items: any[Item] = any(Item(), Item())
    let values: any[int32] = measure(any(1, 2), items.name := `ok`)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(3, 4)\n"


@E2E_SKIP
def test_native_compiler_passes_scalar_arguments_to_distributed_member_calls(tmp_path: Path) -> None:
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
    let counters: any[Counter] = any(Counter(1), Counter(2))
    let values: any[int32] = counters.add(10)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 12)\n"


@E2E_SKIP
def test_native_compiler_distributes_junction_arguments_to_member_calls(tmp_path: Path) -> None:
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
    let counters: any[Counter] = any(Counter(1), Counter(2))
    let values: any[int32] = counters.add(any(10, 20))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 21, 12, 22)\n"


@E2E_SKIP
def test_native_compiler_runs_void_methods_for_each_junction_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn increment(self, amount: int32) -> None:
        self.value := self.value + amount
        return None

fn main() -> None:
    let counters: any[Counter] = any(Counter(1), Counter(2))
    counters.increment(1)
    print(counters.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2, 3)\n"
