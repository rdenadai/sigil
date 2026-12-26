"""Fixed tuple spread in calls for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_list_spread_converts_nested_tuple_element(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let source: list[tuple[list[int32]]] = [([1],)]
    let result: list[tuple[list[float32]]] = [...source]
    let (item,) = result.get(0)
    print(item.get(0) == 1.0)
""",
        "true\n",
    )


def test_list_spread_converts_variadic_tuple_element(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let item: tuple[int32, ...] = (1, 2)
    let source: list[tuple[int32, ...]] = [item]
    let result: list[tuple[float32, ...]] = [...source]
    let (head, ...tail) = result.get(0)
    print(head == 1.0)
""",
        "true\n",
    )


def test_record_spread_converts_fixed_tuple_override(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    values: tuple[int32, ...]
fn main() -> None:
    let base = Box { values: (0,) }
    let source = (1, 2)
    let copy = Box { ...base, values: source }
    let (head, ...tail) = copy.values
    print(head == 1)
""",
        "true\n",
    )


def test_call_spread_boxes_union_argument(tmp_path):
    run_asan(
        tmp_path,
        """fn consume(value: Union[int32, string]) -> int32:
    return 2
fn main() -> None:
    let arguments = (2,)
    print(consume(...arguments))
""",
        "2\n",
    )


def test_record_spread_converts_array_override(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    values: array[float32, 1]
fn main() -> None:
    let base = Box { values: ![0.0] }
    let source: array[int32, 1] = ![1]
    let copy = Box { ...base, values: source }
    print(copy.values.get(0) == 1.0)
""",
        "true\n",
    )


@pytest.mark.parametrize(
    ("kind", "base", "source", "check"),
    [
        ("map[int32, float32]", "{1: 0.0}", "{1: 1}", "copy.values.get(1, 0.0) == 1.0"),
        ("set[float64]", "{0.0}", "{1}", "copy.values.contains(1.0)"),
    ],
)
def test_record_spread_converts_map_and_set_override(tmp_path, kind, base, source, check):
    run_asan(
        tmp_path,
        f"""record Box:
    values: {kind}
fn main() -> None:
    let base = Box {{ values: {base} }}
    let source = {source}
    let copy = Box {{ ...base, values: source }}
    print({check})
""",
        "true\n",
    )


@pytest.mark.parametrize("value", ["Ok(2)", "Err('error')"])
def test_result_constructor_in_assignment_rest(tmp_path, value):
    run_asan(
        tmp_path,
        f"""fn main() -> None:
    let seed: Result[int32, string] = Ok(1)
    let head = 1
    let tail = (seed,)
    (head, ...tail) := (2, {value})
    let (result,) = tail
    match result:
        Ok(number) => print(number)
        Err(message) => print(message)
        _ => print('unexpected')
""",
        "2\n" if value == "Ok(2)" else "error\n",
    )


def test_list_spread_wraps_and_converts_nested_list(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let source: list[list[int32]] = [[1]]
    let other: Option[list[float32]] = [0.0]
    let value: list[Option[list[float32]]] = [...source, other]
    let item = value.get(0) ?? [0.0]
    print(item.get(0) == 1.0)
""",
        "true\n",
    )


@pytest.mark.parametrize("value", ["Ok(2)", "Err('error')"])
@pytest.mark.parametrize(("target", "source"), [("(result,)", "({value},)"), ("(result, _)", "({value}, 0)")])
def test_assignment_contextualizes_result_constructor(tmp_path, value, target, source):
    run_asan(
        tmp_path,
        f"""fn main() -> None:
    let result: Result[int32, string] = Ok(1)
    {target} := {source.format(value=value)}
    match result:
        Ok(number) => print(number)
        Err(message) => print(message)
        _ => print('unexpected')
""",
        "2\n" if value == "Ok(2)" else "error\n",
    )


def test_call_spread_evaluates_tuple_once_and_binds_defaults(tmp_path):
    run_asan(
        tmp_path,
        """fn values() -> tuple[int32, int32]:
    print(1)
    return (2, 3)
fn combine(first: int32, second: int32, third: int32 = 7) -> int32:
    return first * 100 + second * 10 + third
fn main() -> None:
    print(combine(...values()))
    print(combine(...values(), third=4))
""",
        "1\n237\n1\n234\n",
    )


def test_call_spread_releases_managed_method_result(tmp_path):
    run_with_asan(
        tmp_path,
        """class Source:
    pub fn pair(self) -> tuple[string, string]:
        return (input(), input())
fn consume(first: string, second: string) -> None:
    print(first)
    print(second)
    return None
fn main() -> None:
    let source = Source()
    consume(...source.pair())
""",
        "first\nsecond\n",
        input_data="first\nsecond\n",
    )


def test_call_spread_nested_defaults_keep_lexical_bindings(tmp_path):
    run_asan(
        tmp_path,
        """const shared: int32 = 7
fn inner(value: int32 = shared) -> int32:
    return value
fn outer(shared: int32, result: int32 = inner()) -> int32:
    return result
fn main() -> None:
    print(outer(...(42,)))
""",
        "7\n",
    )


def test_call_spread_keeps_managed_arguments_alive(tmp_path):
    run_asan(
        tmp_path,
        """fn values() -> tuple[string, string]:
    return (`hello {1}`, `world {2}`)
fn show(first: string, second: string) -> int32:
    print(first)
    print(second)
    return 7
fn main() -> None:
    print(show(...values()))
    print(show(...(`direct {5}`, `tuple {6}`)))
    let pair = (`a {3}`, `b {4}`)
    print(show(...pair))
""",
        "hello 1\nworld 2\n7\ndirect 5\ntuple 6\n7\na 3\nb 4\n7\n",
    )


def test_call_spread_generic_and_following_positional_argument(tmp_path):
    run_asan(
        tmp_path,
        """fn choose[T](first: T, second: T, third: T) -> int32:
    print(third)
    return 7
fn main() -> None:
    let pair = (`a {1}`, `b {2}`)
    print(choose(...pair, `c {3}`))
""",
        "c 3\n7\n",
    )


def test_call_spread_builtin_function(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let values = (42,)
    print(...values)
""",
        "42\n",
    )


def test_call_spread_print_managed_temporary(tmp_path):
    run_asan(
        tmp_path,
        """fn value() -> tuple[string]:
    return (`hello {2}`,)
fn main() -> None:
    print(...value())
""",
        "hello 2\n",
    )


def test_call_spread_print_list_and_tuple(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let values = ([1, 2],)
    print(...values)
    let pair = (`first {1}`, `second {2}`)
    let nested = (pair,)
    print(...nested)
""",
        "[1, 2]\n(first 1, second 2)\n",
    )


def test_call_spread_len_managed_values(tmp_path):
    run_asan(
        tmp_path,
        """fn words() -> tuple[string]:
    print(1)
    return (`hello {2}`,)
fn main() -> None:
    print(len(...words()))
    let values = ([1, 2, 3],)
    print(len(...values))
""",
        "1\n7\n3\n",
    )


def test_call_spread_abs_evaluates_once(tmp_path):
    run_asan(
        tmp_path,
        """fn value() -> tuple[int32]:
    print(1)
    return (-42,)
fn main() -> None:
    print(abs(...value()))
""",
        "1\n42\n",
    )


def test_call_spread_minmax_with_multiple_contributions(tmp_path):
    run_asan(
        tmp_path,
        """fn pair() -> tuple[int32, int32]:
    print(1)
    return (7, 3)
fn one() -> tuple[int32]:
    print(2)
    return (5,)
fn main() -> None:
    print(min(...pair()))
    print(max(4, ...one()))
""",
        "1\n3\n2\n5\n",
    )


def test_call_spread_range_preserves_argument_order(tmp_path):
    run_asan(
        tmp_path,
        """fn bounds() -> tuple[int32, int32]:
    print(1)
    return (2, 5)
fn main() -> None:
    let cursor = iter(range(...bounds()))
    let values = to_list(cursor)
    let expected: Result[list[int32], PipelineError] = Ok([2, 3, 4])
    print(values == expected)
""",
        "1\ntrue\n",
    )


def test_call_spread_iter_and_next_preserve_managed_source(tmp_path):
    run_asan(
        tmp_path,
        """fn source() -> tuple[list[int32]]:
    print(1)
    return ([2, 3],)
fn main() -> None:
    let cursor = iter(...source())
    let args = (cursor,)
    let first = next(...args)
    let expected: Result[Option[int32], PipelineError] = Ok(2)
    print(first == expected)
""",
        "1\ntrue\n",
    )


def test_call_spread_to_list_consumes_iterator(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let cursor = iter([1, 2])
    let args = (cursor,)
    let result = to_list(...args)
    let expected: Result[list[int32], PipelineError] = Ok([1, 2])
    print(result == expected)
""",
        "true\n",
    )


def test_call_spread_take_and_skip_from_temporary_tuple(tmp_path):
    run_asan(
        tmp_path,
        """fn arguments() -> tuple[list[int32], int32]:
    print(1)
    return ([2, 3, 4], 2)
fn main() -> None:
    let selected_cursor = take(...arguments())
    let tail_cursor = skip(...arguments())
    let selected = to_list(selected_cursor)
    let tail = to_list(tail_cursor)
    let expected: Result[list[int32], PipelineError] = Ok([2, 3])
    let expected_tail: Result[list[int32], PipelineError] = Ok([4])
    print(selected == expected)
    print(tail == expected_tail)
""",
        "1\n1\ntrue\ntrue\n",
    )


def test_call_spread_temporary_adapter_is_released(tmp_path):
    run_asan(
        tmp_path,
        """fn args() -> tuple[list[int32], int32]:
    return ([1, 2, 3], 2)
fn main() -> None:
    let selected = to_list(take(...args()))
    let expected: Result[list[int32], PipelineError] = Ok([1, 2])
    print(selected == expected)
""",
        "true\n",
    )


def test_call_spread_take_with_mixed_positional_arguments(tmp_path):
    run_asan(
        tmp_path,
        """fn count() -> int32:
    print(1)
    return 2
fn main() -> None:
    let sources = ([2, 3, 4],)
    let counts = (2,)
    let first = take(...sources, count())
    let second = skip([2, 3, 4], ...counts)
    let a = to_list(first)
    let b = to_list(second)
    let expected_a: Result[list[int32], PipelineError] = Ok([2, 3])
    let expected_b: Result[list[int32], PipelineError] = Ok([4])
    print(a == expected_a)
    print(b == expected_b)
""",
        "1\ntrue\ntrue\n",
    )


def test_adapter_spread_evaluates_source_before_count_side_effect(tmp_path):
    result = run_program(
        tmp_path,
        """fn count(values: list[int32]) -> tuple[int32]:
    values.append(9)
    return (2,)
fn main() -> Result[None, PipelineError]:
    let values = [1, 2, 3]
    let cursor = take(values, ...count(values))
    let result = try to_list(cursor)
    return Ok(None)
""",
    )
    assert result.returncode != 0
    assert "mutat" in result.stderr.lower()


def test_call_spread_transform_and_filter_callbacks(tmp_path):
    run_asan(
        tmp_path,
        """fn double(value: int32) -> int32:
    return value * 2
fn positive(value: int32) -> bool:
    return value > 0
fn main() -> None:
    let transformed = transform(...([1, 2], double))
    let filtered = filter(...([-1, 2, 3], positive))
    let a = to_list(transformed)
    let b = to_list(filtered)
    let expected_a: Result[list[int32], PipelineError] = Ok([2, 4])
    let expected_b: Result[list[int32], PipelineError] = Ok([2, 3])
    print(a == expected_a)
    print(b == expected_b)
""",
        "true\ntrue\n",
    )


def test_call_spread_transform_retains_captured_callback(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let offset = 4
    let callback: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
    let values = ([1, 2], callback)
    let transformed = transform(...values)
    let result = to_list(transformed)
    let expected: Result[list[int32], PipelineError] = Ok([5, 6])
    print(result == expected)
""",
        "true\n",
    )


def test_call_spread_transform_mixed_arguments(tmp_path):
    run_asan(
        tmp_path,
        """fn double(value: int32) -> int32:
    return value * 2
fn main() -> None:
    let source = ([1, 2],)
    let callback = (double,)
    let first = transform(...source, double)
    let second = transform([3, 4], ...callback)
    let a = to_list(first)
    let b = to_list(second)
    let expected_a: Result[list[int32], PipelineError] = Ok([2, 4])
    let expected_b: Result[list[int32], PipelineError] = Ok([6, 8])
    print(a == expected_a)
    print(b == expected_b)
""",
        "true\ntrue\n",
    )


def test_call_spread_each_with_callback(tmp_path):
    run_asan(
        tmp_path,
        """fn show(value: int32) -> None:
    print(value)
    return None
fn main() -> None:
    let done: Result[None, PipelineError] = each(...([1, 2], show))
    let expected: Result[None, PipelineError] = Ok(None)
    print(done == expected)
""",
        "1\n2\ntrue\n",
    )


def test_call_spread_reduce_with_seed_and_callback(tmp_path):
    run_asan(
        tmp_path,
        """fn add(total: int32, value: int32) -> int32:
    return total + value
fn main() -> None:
    let result: Result[int32, PipelineError] = reduce(...([1, 2, 3], 10, add))
    let expected: Result[int32, PipelineError] = Ok(16)
    print(result == expected)
""",
        "true\n",
    )


def test_call_spread_reduce_managed_seed_and_captured_callback(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let fallback = `fallback {1}`
    let last: Callable[string, string, string] = lambda total: string, value: string -> string => fallback
    let arguments = ([`one {2}`, `two {3}`], fallback, last)
    let result: Result[string, PipelineError] = reduce(...arguments)
    let expected: Result[string, PipelineError] = Ok(`fallback {1}`)
    print(result == expected)
    print(fallback)
""",
        "true\nfallback 1\n",
    )


def test_call_spread_reduce_and_each_mixed_arguments(tmp_path):
    run_asan(
        tmp_path,
        """fn add(total: int32, value: int32) -> int32:
    return total + value
fn show(value: int32) -> None:
    print(value)
    return None
fn main() -> None:
    let source = ([1, 2],)
    let callbacks = (add,)
    let result = reduce(...source, 3, ...callbacks)
    let done = each(...source, show)
    let expected: Result[int32, PipelineError] = Ok(6)
    print(result == expected)
""",
        "1\n2\ntrue\n",
    )


def test_result_constructor_spread_preserves_managed_payload(tmp_path):
    run_asan(
        tmp_path,
        """fn value() -> tuple[string]:
    print(1)
    return (`value {2}`,)
fn main() -> None:
    let success: Result[string, string] = Ok(...value())
    let error: Result[string, string] = Err(...value())
    let expected_ok: Result[string, string] = Ok(`value {2}`)
    let expected_err: Result[string, string] = Err(`value {2}`)
    print(success == expected_ok)
    print(error == expected_err)
""",
        "1\n1\ntrue\ntrue\n",
    )


def test_result_constructor_spread_evaluates_none_tuple(tmp_path):
    run_asan(
        tmp_path,
        """fn value() -> tuple[None]:
    print(1)
    return (None,)
fn main() -> None:
    let result: Result[None, string] = Ok(...value())
    let expected: Result[None, string] = Ok(None)
    let error: Result[string, None] = Err(...value())
    let expected_error: Result[string, None] = Err(None)
    print(result == expected)
    print(error == expected_error)
""",
        "1\n1\ntrue\ntrue\n",
    )


def test_call_spread_none_tuple_argument(tmp_path):
    run_asan(
        tmp_path,
        """fn argument() -> tuple[None]:
    print(1)
    return (None,)
fn accept(value: None) -> int32:
    return 42
fn main() -> None:
    print(accept(...argument()))
""",
        "1\n42\n",
    )


def test_call_spread_none_into_method_and_constructor(tmp_path):
    run_asan(
        tmp_path,
        """class Receiver:
    fn new(value: None):
        print(1)
    pub fn accept(self, value: None) -> int32:
        return 42
fn main() -> None:
    let values = (None,)
    let receiver = Receiver(...values)
    print(receiver.accept(...values))
""",
        "1\n42\n",
    )


def test_call_spread_none_into_callable(tmp_path):
    run_asan(
        tmp_path,
        """fn accept(value: None) -> int32:
    return 42
fn main() -> None:
    let callback: Callable[None, int32] = accept
    let values = (None,)
    print(callback(...values))
""",
        "42\n",
    )


def test_call_spread_none_into_protocol_method(tmp_path):
    run_asan(
        tmp_path,
        """protocol Acceptor:
    fn accept(self, value: None) -> int32
class Receiver:
    pub fn accept(self, value: None) -> int32:
        return 42
fn main() -> None:
    let receiver: Acceptor = Receiver()
    let values = (None,)
    print(receiver.accept(...values))
""",
        "42\n",
    )


def test_result_constructor_spread_keeps_borrowed_list_alive(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let values = ([1, 2],)
    let result: Result[list[int32], string] = Ok(...values)
    let expected: Result[list[int32], string] = Ok([1, 2])
    print(result == expected)
    let (original,) = values
    print(original)
""",
        "true\n[1, 2]\n",
    )


def test_call_spread_multiple_and_empty_tuples(tmp_path):
    run_asan(
        tmp_path,
        """fn combine(a: int32, b: int32, c: int32) -> int32:
    return 100 * a + 10 * b + c
fn main() -> None:
    let empty = ()
    let first = (1,)
    let rest = (2, 3)
    print(combine(...empty, ...first, ...rest))
""",
        "123\n",
    )


def test_call_spread_constructor_and_method(tmp_path):
    run_asan(
        tmp_path,
        """class Pair:
    left: int32
    right: int32
    fn new(left: int32, right: int32):
        self.left = left
        self.right = right
    pub fn add(self, first: int32, second: int32) -> int32:
        return self.left + self.right + first + second
fn main() -> None:
    let args = (1, 2)
    let pair = Pair(...args)
    print(pair.add(...args))
""",
        "6\n",
    )


def test_call_spread_generic_managed_return_is_released(tmp_path):
    run_asan(
        tmp_path,
        """fn choose[T](first: T, second: T, third: T) -> T:
    return third
fn main() -> None:
    let pair = (`a {1}`, `b {2}`)
    print(choose(...pair, `c {3}`))
""",
        "c 3\n",
    )


def test_print_string_keeps_borrowed_values_and_releases_temporaries(tmp_path):
    run_asan(
        tmp_path,
        """fn identity(value: string) -> string:
    return value
fn main() -> None:
    let value = `value {1}`
    print(value)
    print(identity(value))
    print(`temporary {2}`)
    print('literal')
    print(value)
""",
        "value 1\nvalue 1\ntemporary 2\nliteral\nvalue 1\n",
    )


def test_call_spread_in_generic_function(tmp_path):
    run_asan(
        tmp_path,
        """fn show[T](first: T, second: T) -> int32:
    print(first)
    print(second)
    return 7
fn forward[T](values: tuple[T, T]) -> int32:
    return show(...values)
fn main() -> None:
    print(forward((`first {1}`, `second {2}`)))
""",
        "first 1\nsecond 2\n7\n",
    )


def test_a_spread_gives_the_argument_of_a_provided_method(tmp_path):
    """`equals`, `compare` and the arithmetic methods of built-in types, records and derived classes."""
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn num(k: int32) -> int32:
        ...

record Point:
    name: string
    tags: list[string]

@derive(Comparable, Cloneable)
class Level:
    pub n: int32
    pub label: string
    fn new(n: int32, label: string):
        self.n = n
        self.label = label

class Own:
    pub n: int32 = 3
    pub fn compare(self, other: Own) -> int32:
        return self.n - other.n

enum Light:
    Red
    Named { text: string }

fn text(n: int32) -> string:
    return `text number {n}`

fn order[T: Comparable](a: T, b: T) -> int32:
    let one = (b,)
    return a.compare(...one)

fn same[T: Equatable](a: T, b: T) -> bool:
    return a.equals(...(b,))

fn total[T: Addable](a: T, b: T) -> T:
    return a.add(...(b,))

fn pair_of(n: int32) -> tuple[tuple[int32, string]]:
    print('called')
    return ((n, text(n)),)

fn ask() -> int32 & {Ask}:
    let one = (perform Ask.num(3),)
    return (5).compare(...one) + (5).compare(...(perform Ask.num(9),)) * 10

fn main():
    let one = (7,)
    print((5).compare(...one))
    print((5).compare(...(5,)))
    print(1.5.compare(...(0.5,)))
    print(text(1).compare(...(text(2),)))
    let pair = (2, text(2))
    print(pair.compare(...(pair,)))
    print(pair.compare(...pair_of(1)))
    print(pair.equals(...pair_of(2)))
    let point = Point { name: text(3), tags: [text(4)] }
    print(point.equals(...(Point { name: text(3), tags: [text(4)] },)))
    print(point.equals(...(point,)))
    let level = Level(1, text(5))
    print(level.compare(...(Level(2, text(5)),)))
    print(level.equals(...(Level(1, text(5)),)))
    print(Own().compare(...(Own(),)))
    print(Light.Named { text: text(1) }.equals(...(Light.Named { text: text(1) },)))
    let maybe: Option[string] = text(8)
    print(maybe.equals(...(maybe,)))
    print([text(1)].equals(...([text(1)],)))
    print((5).add(...one))
    print((5).subtract(other=7))
    print((2, 3).equals(...((2, 3),), ...()))
    print((5).negate(...()))
    print(order(text(1), text(2)))
    print(order(3, 2))
    print(same(pair, pair))
    print(same(point, point))
    print(total(3, 4))
    print(handle ask():
        effect Ask.num(k) => resume k
    )
""",
        """-1
0
1
-1
0
called
1
called
true
true
true
-1
false
0
true
true
true
12
-2
true
-5
-1
1
true
true
7
-9
""",
    )


def test_a_provided_method_keeps_what_a_spread_gives(tmp_path):
    """The argument converts, replaces the receiver, or fails before the call."""
    run_with_asan(
        tmp_path,
        """@derive(Addable)
record Vec:
    x: int32
    y: int32

@derive(Comparable, Addable)
class Coin:
    pub n: int32
    fn new(n: int32):
        self.n = n

class Holder[T: Comparable]:
    pub value: T
    fn new(value: T):
        self.value = value
    pub fn before(self, other: T) -> bool:
        let one = (other,)
        return self.value.compare(...one) < 0

fn text(n: int32) -> string:
    return `text number {n}`

fn failing(n: int32) -> Result[tuple[string], string]:
    if n > 1:
        return Err(text(n))
    return Ok((text(n),))

fn tried(n: int32) -> Result[bool, string]:
    let words = [text(1)]
    return Ok(words.get(0).equals(...(try failing(n))))

fn main():
    let small: int32 = 4
    let wide: int64 = 5
    print(wide.compare(...(small,)))
    print(wide.add(...(small,)))
    let maybe: Option[string] = text(8)
    print(maybe.equals(...(text(8),)))
    print(maybe.equals(...(None,)))
    let s = text(1)
    print(s.equals(...((s := text(9)),)))
    print(s)
    let pair = (1, text(1))
    print(pair.equals(...((pair := (1, text(2))),)))
    print(pair)
    print(Vec { x: 1, y: 2 }.add(...(Vec { x: 3, y: 4 },)))
    print(Coin(3).add(...(Coin(4),)).n)
    print(Holder(text(1)).before(text(2)))
    print(Holder((1, text(1))).before((0, text(2))))
    print(tried(1))
    print(tried(2))
    let other: Option[tuple[int32, string]] = pair
    print(other?.equals(...(pair,)) ?? false)
    let u: Union[int32, string] = text(3)
    print(u.equals(...(text(3),)))
    pair.equals(...(pair,))
""",
        """1
9
true
false
false
text number 9
false
(1, text number 2)
Vec { x: 4, y: 6 }
7
true
false
Ok(true)
Err(text number 2)
true
true
""",
    )
