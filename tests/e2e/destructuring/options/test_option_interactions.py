"""Option coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import shutil
import signal
import sys

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
    pytest.mark.skipif(
        sys.platform != "linux" or shutil.which("opt") is None, reason="Linux and LLVM opt required for ASan"
    ),
]


def test_optional_void_protocol_return(tmp_path):
    run_asan(
        tmp_path,
        """protocol Runner:
    fn run(self) -> Option[None]
class Worker:
    pub fn show(self) -> None:
        print(7)
class Driver:
    pub fn run(self) -> Option[None]:
        let worker: Option[Worker] = Worker()
        return worker?.show()
fn main() -> None:
    let runner: Runner = Driver()
    runner.run()
""",
        "7\n",
    )


def test_coalesce_converts_collection_before_boxing_union(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let maybe: Option[Union[bool, list[int64]]] = None
    let fallback: list[int32] = [1]
    let value = maybe ?? fallback
""",
        "",
    )


def test_module_optional_expressions_execute_and_short_circuit(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn bump(self) -> None:
        print(1)
        return None
fn fallback() -> int32:
    print(2)
    return 2
let absent: Option[Counter] = None
let value: Option[int32] = None
absent?.bump()
value ?? fallback()
fn main() -> None:
    print(3)
""",
        "2\n3\n",
    )


def test_coalesce_void_call_fallback(tmp_path):
    run_asan(
        tmp_path,
        """fn done() -> None:
    print(7)
    return None
fn main() -> None:
    let option: Option[None] = None
    option ?? done()
""",
        "7\n",
    )


def test_coalesce_chain_short_circuits_owned_operands(tmp_path):
    run_asan(
        tmp_path,
        """fn source(label: string, present: bool) -> Option[string]:
    print(label)
    if present:
        return `selected {label}`
    return None
fn main() -> None:
    print(source('first', false) ?? source('second', true) ?? source('third', true) ?? 'fallback')
    print(source('absent', false) ?? source('also absent', false) ?? 'fallback')
""",
        "first\nsecond\nselected second\nabsent\nalso absent\nfallback\n",
    )


def test_coalesce_converts_union_fallback(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let option: Option[union[int64, string]] = None
    let fallback: union[int32, string] = 7
    let result = option ?? fallback
    let expected: set[union[int64, string]] = {int64(7)}
    print(expected.contains(result))
""",
        "true\n",
    )


def test_nested_option_coalesce_wraps_void_fallback(tmp_path):
    run_asan(
        tmp_path,
        """fn done() -> None:
    print(7)
    return None
fn main() -> None:
    let absent: Option[Option[None]] = None
    let result = absent ?? done()
""",
        "7\n",
    )


@pytest.mark.parametrize("fallback,expected", [("(3, 4)", "3\n"), ("None", "9\n")])
def test_coalesce_converts_optional_fixed_tuple_fallback(tmp_path, fallback, expected):
    run_asan(
        tmp_path,
        f"""fn main() -> None:
    let source: Option[Option[tuple[int32, ...]]] = None
    let fallback: Option[tuple[int32, int32]] = {fallback}
    let result = source ?? fallback
    let (head, ...tail) = result ?? (9,)
    print(head)
""",
        expected,
    )


def test_coalesce_converts_list_fallback_layout(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let absent: Option[list[float32]] = None
    let ints: list[int32] = [1]
    let result = absent ?? ints
    print(result.get(0) == 1.0)
    result.append(2.0)
    print(result.len())
    print(ints.len())
""",
        "true\n2\n1\n",
    )


def test_coalesce_converts_list_spread_fallback_once(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let absent: Option[list[float32]] = None
    let ints: list[int32] = [1]
    let result = absent ?? [...ints]
    print(result.get(0) == 1.0)
""",
        "true\n",
    )


def test_coalesce_converts_map_literal_once(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let missing: Option[map[int32, float32]] = None
    let result = missing ?? {1: 1}
    print(result.get(1, 0.0) == 1.0)
""",
        "true\n",
    )


def test_coalesce_array_literal_converts_once(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let missing: Option[array[float32, 1]] = None
    let result = missing ?? ![1]
    print(result.get(0) == 1.0)
""",
        "true\n",
    )


def test_coalesce_converts_active_result_list_payload(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let missing: Option[Result[list[float32], int64]] = None
    let source: Result[list[int32], int32] = Ok([1])
    let result = missing ?? source
    match result:
        Ok(values) => print(values.get(0) == 1.0)
        _ => print(false)
""",
        "true\n",
    )


def test_coalesce_wraps_and_converts_list_payload(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let absent: Option[Option[list[float32]]] = None
    let source: list[int32] = [1]
    let target = absent ?? source
    let value = target ?? [0.0]
    print(value.get(0) == 1.0)
""",
        "true\n",
    )


def test_assignment_converts_option_list_inside_map(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let wrapped: Option[list[int32]] = [1]
    let source = {1: wrapped}
    let target: map[int32, Option[list[float32]]] = {}
    (target,) := (source,)
    let values = target.get(1, None) ?? [0.0]
    print(values.get(0) == 1.0)
""",
        "true\n",
    )


@pytest.mark.parametrize(
    ("kind", "literal", "access"),
    [
        ("list[int64]", "[2147483648]", "values.get(0)"),
        ("array[int64, 1]", "![2147483648]", "values.get(0)"),
        ("map[int64, int64]", "{2147483648: 2147483648}", "values.get(2147483648, 0)"),
    ],
)
def test_coalesce_contextualizes_wide_collection_literals(tmp_path, kind, literal, access):
    run_asan(
        tmp_path,
        f"""fn main() -> None:
    let absent: Option[{kind}] = None
    let values = absent ?? {literal}
    print({access})
""",
        "2147483648\n",
    )


def test_coalesce_contextualizes_empty_list(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let absent: Option[list[int64]] = None
    let values = absent ?? []
    print(values.len())
""",
        "0\n",
    )


def test_coalesce_contextualizes_empty_list_for_nested_option(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let absent: Option[Option[list[int64]]] = None
    let selected = absent ?? []
    let values = selected ?? [0]
    print(values.len())
""",
        "0\n",
    )


def test_coalesce_contextualizes_list_wrapped_in_option(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let absent: Option[Option[list[int64]]] = None
    let selected = absent ?? [2147483648]
    let values = selected ?? [0]
    print(values.get(0))
""",
        "2147483648\n",
    )


def test_safe_list_field_retypes_elements_for_expected_option(tmp_path):
    run_asan(
        tmp_path,
        """record Item:
    weights: list[int32]
fn main() -> None:
    let present: Option[Item] = Item { weights: [1] }
    let result: Option[list[float32]] = present?.weights
    let values = result ?? [0.0]
    print(values.get(0) == 1.0)
""",
        "true\n",
    )


@pytest.mark.parametrize(
    ("holder", "expected"), [("Holder { content: Ok(Dimensions { length: 7 }) }", "7\n"), ("None", "0\n")]
)
def test_safe_result_field_retypes_record_to_protocol(tmp_path, holder, expected):
    run_asan(
        tmp_path,
        f"""protocol Sized:
    length: int32
record Dimensions:
    length: int32
record Holder:
    content: Result[Dimensions, int32]
fn main() -> None:
    let holder: Option[Holder] = {holder}
    let result: Option[Result[Sized, int32]] = holder?.content
    match result ?? Err(0):
        Ok(value) => print(value.length)
        Err(error) => print(error)
        _ => print(0)
""",
        expected,
    )


def test_coalesce_retyped_array_preserves_mutability(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let missing: Option[array[float32, 1]] = None
    let source: array[int32, 1] = ![1]
    let result = missing ?? source
    result.set(0, 2.0)
    print(result.get(0) == 2.0)
""",
        "true\n",
    )


def test_coalesce_nested_list_preserves_frozen_element(tmp_path):
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let missing: Option[list[list[float32]]] = None
    let frozen: tuple[list[list[int32]], int32] = ([[1]], 0)
    let (source, _) = frozen
    let result = missing ?? source
    let inner = result.get(0)
    inner.append(2.0)
    print(inner.len())
""",
        capture_native_output=True,
    )
    assert result.returncode == -signal.SIGILL


def test_coalesce_retyped_map_preserves_mutability(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let missing: Option[map[int32, float32]] = None
    let source: map[int32, int32] = {1: 1}
    let result = missing ?? source
    result.set(2, 2.0)
    print(result.get(2, 0.0) == 2.0)
""",
        "true\n",
    )


def test_nested_option_coalesce_void_fallback_is_absent(tmp_path):
    run_asan(
        tmp_path,
        """fn done() -> None:
    print(7)
    return None
fn main() -> None:
    let absent: Option[Option[string]] = None
    let result = absent ?? done()
    print(result ?? 'absent')
""",
        "7\nabsent\n",
    )


def test_coalesce_converts_fixed_tuple_fallback_to_variadic(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let absent: Option[tuple[int32, ...]] = None
    let values = (1, 2)
    let (head, ...tail) = absent ?? values
    print(head)
""",
        "1\n",
    )


def test_option_coalesce_managed_optional_fallback_call(tmp_path):
    run_asan(
        tmp_path,
        """fn fallback() -> Option[string]:
    print(1)
    return `fallback {2}`
fn main() -> None:
    let absent: Option[Option[string]] = None
    let result: Option[string] = absent ?? fallback()
    print(result ?? 'none')
""",
        "1\nfallback 2\n",
    )


def test_option_safe_method_spread_skips_tuple_evaluation_for_none(tmp_path):
    run_asan(
        tmp_path,
        """fn arguments() -> tuple[string]:
    print(1)
    return (`value {2}`,)
class User:
    pub fn echo(self, value: string) -> string:
        return value
fn choose(user: Option[User]) -> string:
    return user?.echo(...arguments()) ?? 'none'
fn main() -> None:
    let present: Option[User] = User()
    let absent: Option[User] = None
    print(choose(absent))
    print(choose(present))
""",
        "none\n1\nvalue 2\n",
    )


def test_option_coalesce_nested_ternary_preserves_branch_ownership(tmp_path):
    run_asan(
        tmp_path,
        """fn choose(present: bool, condition: bool) -> string:
    let value: Option[string] = None
    if present:
        value := `present {1}`
    return value ?? (condition ? `first {2}` : `second {3}`)
fn main() -> None:
    print(choose(true, true))
    print(choose(false, true))
    print(choose(false, false))
""",
        "present 1\nfirst 2\nsecond 3\n",
    )


def test_safe_method_releases_temporary_receiver_when_argument_fails(tmp_path):
    run_asan(
        tmp_path,
        """class User:
    pub fn echo(self, value: int32) -> int32:
        return value
fn create() -> Option[User]:
    return User()
fn fail() -> Result[int32, string]:
    return Err(`failure {1}`)
fn choose() -> Result[int32, string]:
    let selected = create()?.echo(try fail()) ?? 0
    return Ok(selected)
fn main() -> None:
    let result = choose()
    let expected: Result[int32, string] = Err(`failure {1}`)
    print(result == expected)
""",
        "true\n",
    )


def test_coalesce_releases_temporaries_when_fallback_propagates_error(tmp_path):
    run_asan(
        tmp_path,
        """fn absent() -> Option[string]:
    print(1)
    return None
fn fail() -> Result[string, string]:
    return Err(`failure {2}`)
fn choose() -> Result[string, string]:
    let value = absent() ?? try fail()
    return Ok(value)
fn main() -> None:
    let result = choose()
    let expected: Result[string, string] = Err(`failure {2}`)
    print(result == expected)
""",
        "1\ntrue\n",
    )


def test_safe_method_releases_earlier_argument_when_later_argument_fails(tmp_path):
    run_asan(
        tmp_path,
        """class User:
    pub fn echo(self, first: string, second: int32) -> string:
        return first
fn fail() -> Result[int32, string]:
    return Err(`failure {1}`)
fn choose() -> Result[string, string]:
    let user: Option[User] = User()
    let value = user?.echo(`temporary {2}`, try fail()) ?? 'none'
    return Ok(value)
fn main() -> None:
    let result = choose()
    let expected: Result[string, string] = Err(`failure {1}`)
    print(result == expected)
""",
        "true\n",
    )


def test_safe_method_releases_spread_argument_when_later_argument_fails(tmp_path):
    run_asan(
        tmp_path,
        """class User:
    pub fn echo(self, first: string, second: int32) -> string:
        return first
fn arguments() -> tuple[string]:
    print(1)
    return (`temporary {2}`,)
fn fail() -> Result[int32, string]:
    return Err(`failure {3}`)
fn choose() -> Result[string, string]:
    let user: Option[User] = User()
    let value = user?.echo(...arguments(), try fail()) ?? 'none'
    return Ok(value)
fn main() -> None:
    let result = choose()
    let expected: Result[string, string] = Err(`failure {3}`)
    print(result == expected)
""",
        "1\ntrue\n",
    )


def test_safe_method_preserves_borrowed_receiver_during_argument_evaluation(tmp_path):
    run_asan(
        tmp_path,
        """class User:
    name: string
    fn new(name: string):
        self.name = name
    pub fn show(self, value: int32) -> string:
        return self.name
let user: Option[User] = User(`old {1}`)
fn change() -> int32:
    user := User(`new {2}`)
    return 0
fn main() -> None:
    print(user?.show(change()) ?? 'none')
    print(user?.name ?? 'none')
""",
        "old 1\nnew 2\n",
    )


def test_safe_method_releases_borrowed_receiver_when_argument_fails(tmp_path):
    run_asan(
        tmp_path,
        """class User:
    pub fn show(self, value: int32) -> int32:
        return value
let user: Option[User] = User()
fn fail() -> Result[int32, string]:
    user := None
    return Err(`failed {1}`)
fn run() -> Result[int32, string]:
    return Ok(user?.show(try fail()) ?? 0)
fn main() -> None:
    let result = run()
    let expected: Result[int32, string] = Err(`failed {1}`)
    print(result == expected)
""",
        "true\n",
    )


def test_option_none_survives_generic_parameter_and_return(tmp_path):
    run_asan(
        tmp_path,
        """class User:
    pub fn show(self) -> None:
        return None
fn identity[T](value: T) -> T:
    return value
fn main() -> None:
    let user: Option[User] = User()
    let present: Option[None] = user?.show()
    let absent: Option[None] = None
    let first = identity(present)
    let second = identity(absent)
    print(first == absent)
    print(second == absent)
""",
        "false\ntrue\n",
    )


def test_none_survives_generic_parameter_and_return(tmp_path):
    run_asan(
        tmp_path,
        """fn identity[T](value: T) -> T:
    return value
fn main() -> None:
    identity(None)
    print(1)
""",
        "1\n",
    )


def test_option_none_survives_record_and_tuple_roundtrip(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    value: Option[None]
class User:
    pub fn show(self) -> None:
        return None
fn relay(value: tuple[Box]) -> tuple[Box]:
    return value
fn main() -> None:
    let user: Option[User] = User()
    let present: Option[None] = user?.show()
    let absent: Option[None] = None
    let (box,) = relay((Box { value: present },))
    print(box.value == absent)
""",
        "false\n",
    )


def test_safe_method_distributes_junction_from_spread(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1
fn main() -> None:
    let counter: Option[Counter] = Counter()
    let values = (any(1, 2),)
    let result = counter?.add(...values)
    let fallback: any[int32, int32] = any(0, 0)
    print(result ?? fallback)
""",
        "any(2, 3)\n",
    )


def test_safe_method_skips_distributed_spread_for_none(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1
fn values() -> tuple[any[int32, int32]]:
    print(1)
    return (any(1, 2),)
fn main() -> None:
    let counter: Option[Counter] = None
    let result = counter?.add(...values())
    let fallback: any[int32, int32] = any(0, 0)
    print(result ?? fallback)
""",
        "any(0, 0)\n",
    )


def test_safe_protocol_method_accepts_spread(tmp_path):
    run_asan(
        tmp_path,
        """protocol Acceptor:
    fn accept(self, value: int32) -> int32
class Receiver:
    pub fn accept(self, value: int32) -> int32:
        return value + 1
fn main() -> None:
    let value: Acceptor = Receiver()
    let present: Option[Acceptor] = value
    let absent: Option[Acceptor] = None
    let args = (41,)
    print(present?.accept(...args) ?? 0)
    print(absent?.accept(...args) ?? 0)
""",
        "42\n0\n",
    )


def test_safe_protocol_method_distributes_spread(tmp_path):
    run_asan(
        tmp_path,
        """protocol Acceptor:
    fn accept(self, value: int32) -> int32
class Receiver:
    pub fn accept(self, value: int32) -> int32:
        return value + 1
fn main() -> None:
    let value: Acceptor = Receiver()
    let present: Option[Acceptor] = value
    let args = (any(1, 2),)
    let fallback = any(0, 0)
    print(present?.accept(...args) ?? fallback)
""",
        "any(2, 3)\n",
    )


def test_safe_distributed_method_releases_receiver_on_argument_error(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub fn add(self, value: int32, other: int32) -> int32:
        return value + other
fn create() -> Option[Counter]:
    return Counter()
fn fail() -> Result[int32, string]:
    return Err(`failure {1}`)
fn run() -> Result[None, string]:
    let values = (any(1, 2),)
    let result = create()?.add(...values, try fail())
    return Ok(None)
fn main() -> None:
    let result = run()
    let expected: Result[None, string] = Err(`failure {1}`)
    print(result == expected)
""",
        "true\n",
    )


def test_safe_access_distributes_over_junction_receiver(tmp_path):
    run_asan(
        tmp_path,
        """class Counter:
    pub number: int32 = 2
    pub fn add(self, value: int32) -> int32:
        return value + self.number
fn main() -> None:
    let counters: Option[any[Counter, Counter]] = any(Counter(), Counter())
    let missing: Option[any[Counter, Counter]] = None
    let fallback = any(0, 0)
    print(counters?.number ?? fallback)
    print(counters?.add(...(1,)) ?? fallback)
    print(missing?.add(...(1,)) ?? fallback)
""",
        "any(2, 2)\nany(3, 3)\nany(0, 0)\n",
    )


def test_coalesce_releases_managed_fallback_method_result(tmp_path):
    run_asan(
        tmp_path,
        """class Factory:
    pub fn text(self) -> string:
        return `text {1}`
fn main() -> None:
    let factory = Factory()
    let missing: Option[string] = None
    print(missing ?? factory.text())
""",
        "text 1\n",
    )


def test_safe_access_releases_managed_optional_method_receiver(tmp_path):
    run_asan(
        tmp_path,
        """class User:
    pub name: string = 'name'
class Factory:
    pub fn find(self) -> Option[User]:
        return User()
fn main() -> None:
    let factory = Factory()
    print(factory.find()?.name ?? 'missing')
""",
        "name\n",
    )
