"""Option coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_option_coalesce_short_circuits_fallback(tmp_path):
    run_asan(
        tmp_path,
        """fn fallback() -> int32:
    print(99)
    return 7
fn main() -> None:
    let present: Option[int32] = 42
    let absent: Option[int32] = None
    print(present ?? fallback())
    print(absent ?? fallback())
""",
        "42\n99\n7\n",
    )


def test_coalesce_result_can_be_member_receiver(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    value: int32
fn main() -> None:
    let source: Option[Box] = None
    let fallback = Box { value: 7 }
    print((source ?? fallback).value)
""",
        "7\n",
    )


def test_coalesce_converts_optional_fixed_tuple_result(tmp_path):
    run_asan(
        tmp_path,
        """fn choose(value: Option[Option[tuple[string, string]]], fallback: Option[tuple[string, string]]) -> Option[tuple[string, ...]]:
    return value ?? fallback
fn main() -> None:
    let number = 3
    let fallback: Option[tuple[string, string]] = (`item {number}`, 'second')
    let (first, ..._) = choose(None, fallback) ?? ('absent',)
    print(first)
    let (absent, ..._) = choose(None, None) ?? ('absent',)
    print(absent)
""",
        "item 3\nabsent\n",
    )


def test_option_coalesce_owns_strings_on_both_branches(tmp_path):
    run_asan(
        tmp_path,
        """fn choose(value: Option[string]) -> string:
    return value ?? `fallback {2}`
fn main() -> None:
    let present: Option[string] = `hello {1}`
    let absent: Option[string] = None
    let first = choose(present)
    let second = choose(absent)
    print(first)
    print(second)
""",
        "hello 1\nfallback 2\n",
    )


def test_option_coalesce_owns_temporary_option_and_list(tmp_path):
    run_asan(
        tmp_path,
        """fn source(present: bool) -> Option[list[string]]:
    if present:
        return [`one {1}`, `two {2}`]
    return None
fn main() -> None:
    let first = source(true) ?? [`fallback {3}`]
    let second = source(false) ?? [`fallback {4}`]
    print(first)
    print(second)
""",
        "[one 1, two 2]\n[fallback 4]\n",
    )


def test_option_coalesce_unwraps_only_one_layer(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let present: Option[Option[int32]] = 42
    let absent: Option[Option[int32]] = None
    let fallback: Option[int32] = 7
    let a: Option[int32] = present ?? fallback
    let b: Option[int32] = absent ?? fallback
    print(a ?? 0)
    print(b ?? 0)
""",
        "42\n7\n",
    )


def test_option_coalesce_complex_values(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let present: Option[complex] = complex(1.0, 2.0)
    let absent: Option[complex] = None
    let first = present ?? complex(3.0, 4.0)
    let second = absent ?? complex(5.0, 6.0)
    print(first == complex(1.0, 2.0))
    print(second == complex(5.0, 6.0))
""",
        "true\ntrue\n",
    )


def test_option_coalesce_discarded_result_releases_values(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let absent: Option[string] = None
    absent ?? `discarded {1}`
""",
        "",
    )


def test_option_coalesce_releases_left_when_fallback_propagates(tmp_path):
    run_asan(
        tmp_path,
        """fn source() -> Option[string]:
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
""",
        "1\ntrue\n",
    )


def test_option_coalesce_widens_fallback_value(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let absent: Option[int64] = None
    let fallback: int32 = 42
    let result = absent ?? fallback
    print(result)
""",
        "42\n",
    )


def test_option_coalesce_wraps_managed_fallback(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let absent: Option[Option[string]] = None
    let result: Option[string] = absent ?? `fallback {1}`
    print(result ?? 'missing')
""",
        "fallback 1\n",
    )


def test_option_coalesce_releases_temporary_member_fallback(tmp_path):
    run_asan(
        tmp_path,
        """record Holder:
    value: string
fn create() -> Holder:
    return Holder { value: `fallback {1}` }
fn main() -> None:
    let absent: Option[string] = None
    let result = absent ?? create().value
    print(result)
""",
        "fallback 1\n",
    )


def test_option_safe_field_access_and_coalesce(tmp_path):
    run_asan(
        tmp_path,
        """record User:
    name: string
fn fallback() -> string:
    print(99)
    return `unknown {1}`
fn main() -> None:
    let present: Option[User] = User { name: `alice {2}` }
    let absent: Option[User] = None
    print(present?.name ?? fallback())
    print(absent?.name ?? fallback())
""",
        "alice 2\n99\nunknown 1\n",
    )


def test_option_safe_access_flattens_option_field(tmp_path):
    run_asan(
        tmp_path,
        """record User:
    nickname: Option[string]
fn main() -> None:
    let present: Option[User] = User { nickname: `alice {1}` }
    let empty: Option[User] = User { nickname: None }
    let missing: Option[User] = None
    print(present?.nickname ?? 'none')
    print(empty?.nickname ?? 'none')
    print(missing?.nickname ?? 'none')
""",
        "alice 1\nnone\nnone\n",
    )


def test_option_safe_method_skips_arguments_and_defaults(tmp_path):
    run_asan(
        tmp_path,
        """fn argument() -> int32:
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
""",
        "0\n1\n2\n7\n",
    )
