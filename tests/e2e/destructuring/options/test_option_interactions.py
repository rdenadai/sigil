"""Option coverage for docs/examples/02-intermediate/18-destructuring.sl."""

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


def test_option_coalesce_managed_optional_fallback_call(tmp_path):
    run_asan(tmp_path, """fn fallback() -> Option[string]:
    print(1)
    return `fallback {2}`
fn main() -> None:
    let absent: Option[Option[string]] = None
    let result: Option[string] = absent ?? fallback()
    print(result ?? 'none')
""", "1\nfallback 2\n")


def test_option_safe_method_spread_skips_tuple_evaluation_for_none(tmp_path):
    run_asan(tmp_path, """fn arguments() -> tuple[string]:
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
""", "none\n1\nvalue 2\n")


def test_option_coalesce_nested_ternary_preserves_branch_ownership(tmp_path):
    run_asan(tmp_path, """fn choose(present: bool, condition: bool) -> string:
    let value: Option[string] = None
    if present:
        value := `present {1}`
    return value ?? (condition ? `first {2}` : `second {3}`)
fn main() -> None:
    print(choose(true, true))
    print(choose(false, true))
    print(choose(false, false))
""", "present 1\nfirst 2\nsecond 3\n")


def test_safe_method_releases_temporary_receiver_when_argument_fails(tmp_path):
    run_asan(tmp_path, """class User:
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
""", "true\n")


def test_coalesce_releases_temporaries_when_fallback_propagates_error(tmp_path):
    run_asan(tmp_path, """fn absent() -> Option[string]:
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
""", "1\ntrue\n")


def test_safe_method_releases_earlier_argument_when_later_argument_fails(tmp_path):
    run_asan(tmp_path, """class User:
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
""", "true\n")


def test_safe_method_releases_spread_argument_when_later_argument_fails(tmp_path):
    run_asan(tmp_path, """class User:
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
""", "1\ntrue\n")


def test_safe_method_preserves_borrowed_receiver_during_argument_evaluation(tmp_path):
    run_asan(tmp_path, """class User:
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
""", "old 1\nnew 2\n")


def test_safe_method_releases_borrowed_receiver_when_argument_fails(tmp_path):
    run_asan(tmp_path, """class User:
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
""", "true\n")


def test_option_none_survives_generic_parameter_and_return(tmp_path):
    run_asan(tmp_path, """class User:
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
""", "false\ntrue\n")


def test_none_survives_generic_parameter_and_return(tmp_path):
    run_asan(tmp_path, """fn identity[T](value: T) -> T:
    return value
fn main() -> None:
    identity(None)
    print(1)
""", "1\n")


def test_option_none_survives_record_and_tuple_roundtrip(tmp_path):
    run_asan(tmp_path, """record Box:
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
""", "false\n")


def test_safe_method_distributes_junction_from_spread(tmp_path):
    run_asan(tmp_path, """class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1
fn main() -> None:
    let counter: Option[Counter] = Counter()
    let values = (any(1, 2),)
    let result = counter?.add(...values)
    let fallback: any[int32, int32] = any(0, 0)
    print(result ?? fallback)
""", "any(2, 3)\n")


def test_safe_method_skips_distributed_spread_for_none(tmp_path):
    run_asan(tmp_path, """class Counter:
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
""", "any(0, 0)\n")


def test_safe_protocol_method_accepts_spread(tmp_path):
    run_asan(tmp_path, """protocol Acceptor:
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
""", "42\n0\n")


def test_safe_protocol_method_distributes_spread(tmp_path):
    run_asan(tmp_path, """protocol Acceptor:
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
""", "any(2, 3)\n")


def test_safe_distributed_method_releases_receiver_on_argument_error(tmp_path):
    run_asan(tmp_path, """class Counter:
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
""", "true\n")


def test_safe_access_distributes_over_junction_receiver(tmp_path):
    run_asan(tmp_path, """class Counter:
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
""", "any(2, 2)\nany(3, 3)\nany(0, 0)\n")


def test_coalesce_releases_managed_fallback_method_result(tmp_path):
    run_asan(tmp_path, """class Factory:
    pub fn text(self) -> string:
        return `text {1}`
fn main() -> None:
    let factory = Factory()
    let missing: Option[string] = None
    print(missing ?? factory.text())
""", "text 1\n")


def test_safe_access_releases_managed_optional_method_receiver(tmp_path):
    run_asan(tmp_path, """class User:
    pub name: string = 'name'
class Factory:
    pub fn find(self) -> Option[User]:
        return User()
fn main() -> None:
    let factory = Factory()
    print(factory.find()?.name ?? 'missing')
""", "name\n")
