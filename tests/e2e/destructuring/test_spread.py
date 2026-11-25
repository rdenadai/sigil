"""Spread coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_call_spread_evaluates_tuple_once_and_binds_defaults(tmp_path):
    run_asan(tmp_path, """fn values() -> tuple[int32, int32]:
    print(1)
    return (2, 3)
fn combine(first: int32, second: int32, third: int32 = 7) -> int32:
    return first * 100 + second * 10 + third
fn main() -> None:
    print(combine(...values()))
    print(combine(...values(), third=4))
""", "1\n237\n1\n234\n")


def test_call_spread_keeps_managed_arguments_alive(tmp_path):
    run_asan(tmp_path, """fn values() -> tuple[string, string]:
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
""", "hello 1\nworld 2\n7\ndirect 5\ntuple 6\n7\na 3\nb 4\n7\n")


def test_call_spread_generic_and_following_positional_argument(tmp_path):
    run_asan(tmp_path, """fn choose[T](first: T, second: T, third: T) -> int32:
    print(third)
    return 7
fn main() -> None:
    let pair = (`a {1}`, `b {2}`)
    print(choose(...pair, `c {3}`))
""", "c 3\n7\n")


def test_call_spread_builtin_function(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let values = (42,)
    print(...values)
""", "42\n")


def test_call_spread_print_managed_temporary(tmp_path):
    run_asan(tmp_path, """fn value() -> tuple[string]:
    return (`hello {2}`,)
fn main() -> None:
    print(...value())
""", "hello 2\n")


def test_call_spread_print_list_and_tuple(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let values = ([1, 2],)
    print(...values)
    let pair = (`first {1}`, `second {2}`)
    let nested = (pair,)
    print(...nested)
""", "[1, 2]\n[first 1, second 2]\n")


def test_call_spread_len_managed_values(tmp_path):
    run_asan(tmp_path, """fn words() -> tuple[string]:
    print(1)
    return (`hello {2}`,)
fn main() -> None:
    print(len(...words()))
    let values = ([1, 2, 3],)
    print(len(...values))
""", "1\n7\n3\n")


def test_call_spread_abs_evaluates_once(tmp_path):
    run_asan(tmp_path, """fn value() -> tuple[int32]:
    print(1)
    return (-42,)
fn main() -> None:
    print(abs(...value()))
""", "1\n42\n")


def test_call_spread_minmax_with_multiple_contributions(tmp_path):
    run_asan(tmp_path, """fn pair() -> tuple[int32, int32]:
    print(1)
    return (7, 3)
fn one() -> tuple[int32]:
    print(2)
    return (5,)
fn main() -> None:
    print(min(...pair()))
    print(max(4, ...one()))
""", "1\n3\n2\n5\n")


def test_call_spread_range_preserves_argument_order(tmp_path):
    run_asan(tmp_path, """fn bounds() -> tuple[int32, int32]:
    print(1)
    return (2, 5)
fn main() -> None:
    let cursor = iter(range(...bounds()))
    let values = to_list(cursor)
    let expected: Result[list[int32], PipelineError] = Ok([2, 3, 4])
    print(values == expected)
""", "1\ntrue\n")


def test_call_spread_iter_and_next_preserve_managed_source(tmp_path):
    run_asan(tmp_path, """fn source() -> tuple[list[int32]]:
    print(1)
    return ([2, 3],)
fn main() -> None:
    let cursor = iter(...source())
    let args = (cursor,)
    let first = next(...args)
    let expected: Result[Option[int32], PipelineError] = Ok(2)
    print(first == expected)
""", "1\ntrue\n")


def test_call_spread_to_list_consumes_iterator(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let cursor = iter([1, 2])
    let args = (cursor,)
    let result = to_list(...args)
    let expected: Result[list[int32], PipelineError] = Ok([1, 2])
    print(result == expected)
""", "true\n")


def test_call_spread_take_and_skip_from_temporary_tuple(tmp_path):
    run_asan(tmp_path, """fn arguments() -> tuple[list[int32], int32]:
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
""", "1\n1\ntrue\ntrue\n")


def test_call_spread_temporary_adapter_is_released(tmp_path):
    run_asan(tmp_path, """fn args() -> tuple[list[int32], int32]:
    return ([1, 2, 3], 2)
fn main() -> None:
    let selected = to_list(take(...args()))
    let expected: Result[list[int32], PipelineError] = Ok([1, 2])
    print(selected == expected)
""", "true\n")


def test_call_spread_take_with_mixed_positional_arguments(tmp_path):
    run_asan(tmp_path, """fn count() -> int32:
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
""", "1\ntrue\ntrue\n")


def test_adapter_spread_evaluates_source_before_count_side_effect(tmp_path):
    result = run_program(tmp_path, """fn count(values: list[int32]) -> tuple[int32]:
    values.append(9)
    return (2,)
fn main() -> Result[None, PipelineError]:
    let values = [1, 2, 3]
    let cursor = take(values, ...count(values))
    let result = try to_list(cursor)
    return Ok(None)
""")
    assert result.returncode != 0
    assert "mutat" in result.stderr.lower()


def test_call_spread_transform_and_filter_callbacks(tmp_path):
    run_asan(tmp_path, """fn double(value: int32) -> int32:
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
""", "true\ntrue\n")


def test_call_spread_transform_retains_captured_callback(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let offset = 4
    let callback: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
    let values = ([1, 2], callback)
    let transformed = transform(...values)
    let result = to_list(transformed)
    let expected: Result[list[int32], PipelineError] = Ok([5, 6])
    print(result == expected)
""", "true\n")


def test_call_spread_transform_mixed_arguments(tmp_path):
    run_asan(tmp_path, """fn double(value: int32) -> int32:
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
""", "true\ntrue\n")


def test_call_spread_each_with_callback(tmp_path):
    run_asan(tmp_path, """fn show(value: int32) -> None:
    print(value)
    return None
fn main() -> None:
    let done: Result[None, PipelineError] = each(...([1, 2], show))
    let expected: Result[None, PipelineError] = Ok(None)
    print(done == expected)
""", "1\n2\ntrue\n")


def test_call_spread_reduce_with_seed_and_callback(tmp_path):
    run_asan(tmp_path, """fn add(total: int32, value: int32) -> int32:
    return total + value
fn main() -> None:
    let result: Result[int32, PipelineError] = reduce(...([1, 2, 3], 10, add))
    let expected: Result[int32, PipelineError] = Ok(16)
    print(result == expected)
""", "true\n")


def test_call_spread_reduce_managed_seed_and_captured_callback(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let fallback = `fallback {1}`
    let last: Callable[string, string, string] = lambda total: string, value: string -> string => fallback
    let arguments = ([`one {2}`, `two {3}`], fallback, last)
    let result: Result[string, PipelineError] = reduce(...arguments)
    let expected: Result[string, PipelineError] = Ok(`fallback {1}`)
    print(result == expected)
    print(fallback)
""", "true\nfallback 1\n")


def test_call_spread_reduce_and_each_mixed_arguments(tmp_path):
    run_asan(tmp_path, """fn add(total: int32, value: int32) -> int32:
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
""", "1\n2\ntrue\n")


def test_result_constructor_spread_preserves_managed_payload(tmp_path):
    run_asan(tmp_path, """fn value() -> tuple[string]:
    print(1)
    return (`value {2}`,)
fn main() -> None:
    let success: Result[string, string] = Ok(...value())
    let error: Result[string, string] = Err(...value())
    let expected_ok: Result[string, string] = Ok(`value {2}`)
    let expected_err: Result[string, string] = Err(`value {2}`)
    print(success == expected_ok)
    print(error == expected_err)
""", "1\n1\ntrue\ntrue\n")


def test_result_constructor_spread_evaluates_none_tuple(tmp_path):
    run_asan(tmp_path, """fn value() -> tuple[None]:
    print(1)
    return (None,)
fn main() -> None:
    let result: Result[None, string] = Ok(...value())
    let expected: Result[None, string] = Ok(None)
    let error: Result[string, None] = Err(...value())
    let expected_error: Result[string, None] = Err(None)
    print(result == expected)
    print(error == expected_error)
""", "1\n1\ntrue\ntrue\n")


def test_call_spread_none_tuple_argument(tmp_path):
    run_asan(tmp_path, """fn argument() -> tuple[None]:
    print(1)
    return (None,)
fn accept(value: None) -> int32:
    return 42
fn main() -> None:
    print(accept(...argument()))
""", "1\n42\n")


def test_call_spread_none_into_method_and_constructor(tmp_path):
    run_asan(tmp_path, """class Receiver:
    fn new(value: None):
        print(1)
    pub fn accept(self, value: None) -> int32:
        return 42
fn main() -> None:
    let values = (None,)
    let receiver = Receiver(...values)
    print(receiver.accept(...values))
""", "1\n42\n")


def test_call_spread_none_into_callable(tmp_path):
    run_asan(tmp_path, """fn accept(value: None) -> int32:
    return 42
fn main() -> None:
    let callback: Callable[None, int32] = accept
    let values = (None,)
    print(callback(...values))
""", "42\n")


def test_call_spread_none_into_protocol_method(tmp_path):
    run_asan(tmp_path, """protocol Acceptor:
    fn accept(self, value: None) -> int32
class Receiver:
    pub fn accept(self, value: None) -> int32:
        return 42
fn main() -> None:
    let receiver: Acceptor = Receiver()
    let values = (None,)
    print(receiver.accept(...values))
""", "42\n")


def test_result_constructor_spread_keeps_borrowed_list_alive(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let values = ([1, 2],)
    let result: Result[list[int32], string] = Ok(...values)
    let expected: Result[list[int32], string] = Ok([1, 2])
    print(result == expected)
    let (original,) = values
    print(original)
""", "true\n[1, 2]\n")


def test_option_coalesce_short_circuits_fallback(tmp_path):
    run_asan(tmp_path, """fn fallback() -> int32:
    print(99)
    return 7
fn main() -> None:
    let present: Option[int32] = 42
    let absent: Option[int32] = None
    print(present ?? fallback())
    print(absent ?? fallback())
""", "42\n99\n7\n")


def test_option_coalesce_owns_strings_on_both_branches(tmp_path):
    run_asan(tmp_path, """fn choose(value: Option[string]) -> string:
    return value ?? `fallback {2}`
fn main() -> None:
    let present: Option[string] = `hello {1}`
    let absent: Option[string] = None
    let first = choose(present)
    let second = choose(absent)
    print(first)
    print(second)
""", "hello 1\nfallback 2\n")


def test_option_coalesce_owns_temporary_option_and_list(tmp_path):
    run_asan(tmp_path, """fn source(present: bool) -> Option[list[string]]:
    if present:
        return [`one {1}`, `two {2}`]
    return None
fn main() -> None:
    let first = source(true) ?? [`fallback {3}`]
    let second = source(false) ?? [`fallback {4}`]
    print(first)
    print(second)
""", "[one 1, two 2]\n[fallback 4]\n")


def test_option_coalesce_unwraps_only_one_layer(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let present: Option[Option[int32]] = 42
    let absent: Option[Option[int32]] = None
    let fallback: Option[int32] = 7
    let a: Option[int32] = present ?? fallback
    let b: Option[int32] = absent ?? fallback
    print(a ?? 0)
    print(b ?? 0)
""", "42\n7\n")


def test_option_coalesce_complex_values(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let present: Option[complex] = complex(1.0, 2.0)
    let absent: Option[complex] = None
    let first = present ?? complex(3.0, 4.0)
    let second = absent ?? complex(5.0, 6.0)
    print(first == complex(1.0, 2.0))
    print(second == complex(5.0, 6.0))
""", "true\ntrue\n")


def test_option_coalesce_discarded_result_releases_values(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let absent: Option[string] = None
    absent ?? `discarded {1}`
""", "")


def test_option_coalesce_releases_left_when_fallback_propagates(tmp_path):
    run_asan(tmp_path, """fn source() -> Option[string]:
    print(1)
    return None
fn fail() -> Result[string, string]:
    return Err(`failure {2}`)
fn choose() -> Result[string, string]:
    let selected = source() ?? (try fail())
    return Ok(selected)
fn main() -> None:
    let result = choose()
    let expected: Result[string, string] = Err(`failure {2}`)
    print(result == expected)
""", "1\ntrue\n")


def test_option_coalesce_widens_fallback_value(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let absent: Option[int64] = None
    let fallback: int32 = 42
    let result = absent ?? fallback
    print(result)
""", "42\n")


def test_option_coalesce_wraps_managed_fallback(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let absent: Option[Option[string]] = None
    let result: Option[string] = absent ?? `fallback {1}`
    print(result ?? 'missing')
""", "fallback 1\n")


def test_option_coalesce_releases_temporary_member_fallback(tmp_path):
    run_asan(tmp_path, """record Holder:
    value: string
fn create() -> Holder:
    return Holder { value: `fallback {1}` }
fn main() -> None:
    let absent: Option[string] = None
    let result = absent ?? create().value
    print(result)
""", "fallback 1\n")


def test_option_safe_field_access_and_coalesce(tmp_path):
    run_asan(tmp_path, """record User:
    name: string
fn fallback() -> string:
    print(99)
    return `unknown {1}`
fn main() -> None:
    let present: Option[User] = User { name: `alice {2}` }
    let absent: Option[User] = None
    print(present?.name ?? fallback())
    print(absent?.name ?? fallback())
""", "alice 2\n99\nunknown 1\n")


def test_option_safe_access_flattens_option_field(tmp_path):
    run_asan(tmp_path, """record User:
    nickname: Option[string]
fn main() -> None:
    let present: Option[User] = User { nickname: `alice {1}` }
    let empty: Option[User] = User { nickname: None }
    let missing: Option[User] = None
    print(present?.nickname ?? 'none')
    print(empty?.nickname ?? 'none')
    print(missing?.nickname ?? 'none')
""", "alice 1\nnone\nnone\n")


def test_option_safe_method_skips_arguments_and_defaults(tmp_path):
    run_asan(tmp_path, """fn argument() -> int32:
    print(1)
    return 3
fn default_value() -> int32:
    print(2)
    return 4
class Counter:
    pub fn add(self, value: int32, bonus: int32 = default_value()) -> int32:
        return value + bonus
fn main() -> None:
    let present: Option[Counter] = Counter()
    let absent: Option[Counter] = None
    print(absent?.add(argument()) ?? 0)
    print(present?.add(argument()) ?? 0)
""", "0\n1\n2\n7\n")


def test_option_safe_method_owns_returned_string(tmp_path):
    run_asan(tmp_path, """class User:
    pub fn label(self) -> string:
        return `label {1}`
fn main() -> None:
    let user: Option[User] = User()
    let result = user?.label() ?? 'none'
    print(result)
""", "label 1\n")


def test_option_safe_method_managed_return_with_none_branch(tmp_path):
    run_asan(tmp_path, """class User:
    pub fn label(self) -> string:
        return `label {1}`
fn choose(user: Option[User]) -> string:
    return user?.label() ?? 'none'
fn main() -> None:
    let present: Option[User] = User()
    let absent: Option[User] = None
    print(choose(present))
    print(choose(absent))
""", "label 1\nnone\n")


def test_option_safe_method_flattens_returned_option(tmp_path):
    run_asan(tmp_path, """class User:
    pub fn nickname(self) -> Option[string]:
        return `name {1}`
fn choose(user: Option[User]) -> string:
    return user?.nickname() ?? 'none'
fn main() -> None:
    let present: Option[User] = User()
    let absent: Option[User] = None
    print(choose(present))
    print(choose(absent))
""", "name 1\nnone\n")


def test_option_safe_chaining_nested_records(tmp_path):
    run_asan(tmp_path, """record Profile:
    name: string
record User:
    profile: Option[Profile]
fn main() -> None:
    let present: Option[User] = User { profile: Profile { name: `name {1}` } }
    let empty: Option[User] = User { profile: None }
    let absent: Option[User] = None
    print(present?.profile?.name ?? 'none')
    print(empty?.profile?.name ?? 'none')
    print(absent?.profile?.name ?? 'none')
""", "name 1\nnone\nnone\n")


def test_option_safe_discarded_method_result(tmp_path):
    run_asan(tmp_path, """class User:
    pub fn label(self) -> string:
        return `name {1}`
fn main() -> None:
    let user: Option[User] = User()
    user?.label()
""", "")


def test_option_safe_none_return(tmp_path):
    run_asan(tmp_path, """class User:
    pub fn show(self) -> None:
        print(1)
        return None
fn main() -> None:
    let user: Option[User] = User()
    let absent: Option[User] = None
    user?.show()
    absent?.show()
""", "1\n")


def test_option_safe_none_return_distinguishes_presence(tmp_path):
    run_asan(tmp_path, """class User:
    pub fn show(self) -> None:
        return None
fn main() -> None:
    let user: Option[User] = User()
    let absent: Option[User] = None
    let some: Option[None] = user?.show()
    let missing: Option[None] = absent?.show()
    let empty: Option[None] = None
    print(some == empty)
    print(missing == empty)
""", "false\ntrue\n")


def test_option_coalesce_none_payload_short_circuits(tmp_path):
    run_asan(tmp_path, """class User:
    pub fn show(self) -> None:
        print(1)
        return None
fn main() -> None:
    let user: Option[User] = User()
    let absent: Option[User] = None
    user?.show() ?? None
    absent?.show() ?? None
""", "1\n")


def test_option_safe_list_method(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let present: Option[list[int32]] = [1, 2]
    let absent: Option[list[int32]] = None
    print(present?.len() ?? 0)
    print(absent?.len() ?? 0)
""", "2\n0\n")


def test_option_safe_generic_method_with_named_argument(tmp_path):
    run_asan(tmp_path, """class Identity:
    pub fn echo[T](self, value: T) -> T:
        return value
fn main() -> None:
    let present: Option[Identity] = Identity()
    let absent: Option[Identity] = None
    print(present?.echo[int32](value=42) ?? 0)
    print(absent?.echo[int32](value=42) ?? 0)
""", "42\n0\n")


def test_option_safe_temporary_receiver_evaluated_once(tmp_path):
    run_asan(tmp_path, """record User:
    name: string
fn find(present: bool) -> Option[User]:
    print(1)
    if present:
        return User { name: `name {2}` }
    return None
fn main() -> None:
    print(find(true)?.name ?? 'none')
    print(find(false)?.name ?? 'none')
""", "1\nname 2\n1\nnone\n")


def test_option_safe_method_owns_result_payload(tmp_path):
    run_asan(tmp_path, """class User:
    pub fn load(self) -> Result[string, string]:
        return Ok(`name {1}`)
fn choose(user: Option[User]) -> Option[Result[string, string]]:
    return user?.load()
fn main() -> None:
    let present: Option[User] = User()
    let absent: Option[User] = None
    let result = choose(present)
    let missing = choose(absent)
    let expected: Option[Result[string, string]] = Ok(`name {1}`)
    let empty: Option[Result[string, string]] = None
    print(result == expected)
    print(missing == empty)
""", "true\ntrue\n")


def test_option_safe_method_releases_branch_argument_temporaries(tmp_path):
    run_asan(tmp_path, """record Holder:
    value: string
fn create() -> Holder:
    print(1)
    return Holder { value: `name {2}` }
class User:
    pub fn echo(self, value: string) -> string:
        return value
fn choose(user: Option[User]) -> string:
    return user?.echo(create().value) ?? 'none'
fn main() -> None:
    let present: Option[User] = User()
    let absent: Option[User] = None
    print(choose(absent))
    print(choose(present))
""", "none\n1\nname 2\n")


def test_option_safe_method_skips_failing_argument_for_none(tmp_path):
    run_asan(tmp_path, """fn fail() -> Result[int32, string]:
    print(1)
    return Err(`failure {2}`)
class User:
    pub fn echo(self, value: int32) -> int32:
        return value
fn choose(user: Option[User]) -> Result[int32, string]:
    let value = user?.echo(try fail()) ?? 7
    return Ok(value)
fn main() -> None:
    let absent: Option[User] = None
    let present: Option[User] = User()
    let first = choose(absent)
    let second = choose(present)
    let expected_ok: Result[int32, string] = Ok(7)
    let expected_err: Result[int32, string] = Err(`failure {2}`)
    print(first == expected_ok)
    print(second == expected_err)
""", "1\ntrue\ntrue\n")


def test_option_safe_complex_field_keeps_owned_value(tmp_path):
    run_asan(tmp_path, """record Holder:
    value: complex
fn make() -> Option[Holder]:
    return Holder { value: complex(1.0, 2.0) }
fn main() -> None:
    let value = make()?.value ?? complex(3.0, 4.0)
    print(value == complex(1.0, 2.0))
""", "true\n")


def test_call_spread_multiple_and_empty_tuples(tmp_path):
    run_asan(tmp_path, """fn combine(a: int32, b: int32, c: int32) -> int32:
    return 100 * a + 10 * b + c
fn main() -> None:
    let empty = ()
    let first = (1,)
    let rest = (2, 3)
    print(combine(...empty, ...first, ...rest))
""", "123\n")


def test_call_spread_constructor_and_method(tmp_path):
    run_asan(tmp_path, """class Pair:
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
""", "6\n")


def test_call_spread_generic_managed_return_is_released(tmp_path):
    run_asan(tmp_path, """fn choose[T](first: T, second: T, third: T) -> T:
    return third
fn main() -> None:
    let pair = (`a {1}`, `b {2}`)
    print(choose(...pair, `c {3}`))
""", "c 3\n")


def test_print_string_keeps_borrowed_values_and_releases_temporaries(tmp_path):
    run_asan(tmp_path, """fn identity(value: string) -> string:
    return value
fn main() -> None:
    let value = `value {1}`
    print(value)
    print(identity(value))
    print(`temporary {2}`)
    print('literal')
    print(value)
""", "value 1\nvalue 1\ntemporary 2\nliteral\nvalue 1\n")


def test_call_spread_in_generic_function(tmp_path):
    run_asan(tmp_path, """fn show[T](first: T, second: T) -> int32:
    print(first)
    print(second)
    return 7
fn forward[T](values: tuple[T, T]) -> int32:
    return show(...values)
fn main() -> None:
    print(forward((`first {1}`, `second {2}`)))
""", "first 1\nsecond 2\n7\n")


def test_list_spread_evaluates_in_order_and_copies_managed_elements(tmp_path):
    run_asan(tmp_path, """fn make() -> list[string]:
    print(1)
    return [`first {2}`, `second {3}`]
fn last() -> string:
    print(4)
    return `last {5}`
fn main() -> None:
    let source = make()
    let combined = [...source, last(), ...make()]
    source.append(`later {6}`)
    print(combined)
    print(source)
""", "1\n4\n1\n[first 2, second 3, last 5, first 2, second 3]\n[first 2, second 3, later 6]\n")


def test_list_spread_supports_empty_bool_and_nested_lists(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let flags: list[bool] = []
    let combined = [true, ...flags, false]
    print(combined)
    let inner = [1, 2]
    let outer = [inner]
    let copied = [...outer]
    match copied:
        [head] => print(head)
        _ => print(0)
    match outer:
        [head] => print(head)
        _ => print(0)
""", "[true, false]\n[1, 2]\n[1, 2]\n")


def test_list_spread_copies_before_later_side_effects(tmp_path):
    run_asan(tmp_path, """fn mutate(values: list[int32]) -> int32:
    values.append(3)
    return 9
fn main() -> None:
    let source = [1, 2]
    let result = [...source, mutate(source), ...source]
    print(result)
""", "[1, 2, 9, 1, 2, 3]\n")


def test_list_spread_from_temporary_record_field(tmp_path):
    run_asan(tmp_path, """record Holder:
    items: list[string]
fn make() -> Holder:
    return Holder { items: [`item {1}`] }
fn main() -> None:
    let result = [...make().items]
    print(result)
""", "[item 1]\n")


def test_record_spread_evaluates_in_order_and_last_value_wins(tmp_path):
    run_asan(tmp_path, """fn default_label() -> string:
    print(99)
    return 'default'
record Config:
    port: int32
    label: string = default_label()
fn number() -> int32:
    print(1)
    return 1
fn make() -> Config:
    print(2)
    return Config { port: 20, label: `label {3}` }
fn final_port() -> int32:
    print(4)
    return 40
fn main() -> None:
    let result = Config { port: number(), ...make(), port: final_port() }
    print(result.port)
    print(result.label)
""", "1\n2\n4\n40\nlabel 3\n")


def test_record_spread_preserves_managed_fields_and_generic_type(tmp_path):
    run_asan(tmp_path, """record Box[T]:
    value: T
    items: list[string]
fn build() -> Box[string]:
    return Box[string] { value: `old {1}`, items: [`item {2}`] }
fn main() -> None:
    let source = build()
    let result = Box { value: `discarded {3}`, ...source, value: `new {4}` }
    print(result.value)
    print(result.items)
    print(source.value)
    let nested = Box[string] { ...Box[string] { ...result }, value: `nested {5}` }
    print(nested.value)
    print(nested.items)
""", "new 4\n[item 2]\nold 1\nnested 5\n[item 2]\n")


def test_record_spread_supports_nested_record_and_tuple_fields(tmp_path):
    run_asan(tmp_path, """record Inner:
    text: string
record Outer:
    inner: Inner
    pair: tuple[string, string]
fn main() -> None:
    let source = Outer { inner: Inner { text: `inner {1}` }, pair: (`left {2}`, `right {3}`) }
    let copy = Outer { ...source, inner: Inner { text: `new {4}` } }
    let (left, right) = copy.pair
    print(copy.inner.text)
    print(left)
    print(right)
    print(source.inner.text)
""", "new 4\nleft 2\nright 3\ninner 1\n")


def test_record_spread_in_generic_function(tmp_path):
    run_asan(tmp_path, """record Box[T]:
    value: T
fn replace[T](source: Box[T], value: T) -> Box[T]:
    return Box { ...source, value: value }
fn main() -> None:
    let source = Box[string] { value: `old {1}` }
    let result = replace(source, `new {2}`)
    print(source.value)
    print(result.value)
""", "old 1\nnew 2\n")


def test_record_spread_temporary_can_be_destructured(tmp_path):
    run_asan(tmp_path, """record Box:
    value: string
    other: string
fn main() -> None:
    let Box { value, other } = Box { ...Box { value: `first {1}`, other: `second {2}` }, value: `new {3}` }
    print(value)
    print(other)
""", "new 3\nsecond 2\n")


def test_record_spread_snapshots_overridden_collection_field(tmp_path):
    run_asan(tmp_path, """record Config:
    values: list[int32]
fn main() -> None:
    let source = [1]
    let base = Config { values: [9] }
    let result = Config { ...base, values: source }
    source.append(2)
    print(result.values)
    print(source)
""", "[1]\n[1, 2]\n")
