"""Optional method ownership for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_option_safe_method_owns_returned_string(tmp_path):
    run_asan(
        tmp_path,
        """class User:
    pub fn label(self) -> string:
        return `label {1}`
fn main() -> None:
    let user: Option[User] = User()
    let result = user?.label() ?? 'none'
    print(result)
""",
        "label 1\n",
    )


def test_option_safe_method_managed_return_with_none_branch(tmp_path):
    run_asan(
        tmp_path,
        """class User:
    pub fn label(self) -> string:
        return `label {1}`
fn choose(user: Option[User]) -> string:
    return user?.label() ?? 'none'
fn main() -> None:
    let present: Option[User] = User()
    let absent: Option[User] = None
    print(choose(present))
    print(choose(absent))
""",
        "label 1\nnone\n",
    )


def test_option_safe_method_flattens_returned_option(tmp_path):
    run_asan(
        tmp_path,
        """class User:
    pub fn nickname(self) -> Option[string]:
        return `name {1}`
fn choose(user: Option[User]) -> string:
    return user?.nickname() ?? 'none'
fn main() -> None:
    let present: Option[User] = User()
    let absent: Option[User] = None
    print(choose(present))
    print(choose(absent))
""",
        "name 1\nnone\n",
    )


def test_option_safe_chaining_nested_records(tmp_path):
    run_asan(
        tmp_path,
        """record Profile:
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
""",
        "name 1\nnone\nnone\n",
    )


def test_option_safe_discarded_method_result(tmp_path):
    run_asan(
        tmp_path,
        """class User:
    pub fn label(self) -> string:
        return `name {1}`
fn main() -> None:
    let user: Option[User] = User()
    user?.label()
""",
        "",
    )


def test_option_safe_none_return(tmp_path):
    run_asan(
        tmp_path,
        """class User:
    pub fn show(self) -> None:
        print(1)
        return None
fn main() -> None:
    let user: Option[User] = User()
    let absent: Option[User] = None
    user?.show()
    absent?.show()
""",
        "1\n",
    )


def test_option_safe_none_return_distinguishes_presence(tmp_path):
    run_asan(
        tmp_path,
        """class User:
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
""",
        "false\ntrue\n",
    )


def test_option_coalesce_none_payload_short_circuits(tmp_path):
    run_asan(
        tmp_path,
        """class User:
    pub fn show(self) -> None:
        print(1)
        return None
fn main() -> None:
    let user: Option[User] = User()
    let absent: Option[User] = None
    user?.show() ?? None
    absent?.show() ?? None
""",
        "1\n",
    )


def test_option_safe_list_method(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let present: Option[list[int32]] = [1, 2]
    let absent: Option[list[int32]] = None
    print(present?.len() ?? 0)
    print(absent?.len() ?? 0)
""",
        "2\n0\n",
    )


def test_option_safe_generic_method_with_named_argument(tmp_path):
    run_asan(
        tmp_path,
        """class Identity:
    pub fn echo[T](self, value: T) -> T:
        return value
fn main() -> None:
    let present: Option[Identity] = Identity()
    let absent: Option[Identity] = None
    print(present?.echo[int32](value=42) ?? 0)
    print(absent?.echo[int32](value=42) ?? 0)
""",
        "42\n0\n",
    )


def test_option_safe_temporary_receiver_evaluated_once(tmp_path):
    run_asan(
        tmp_path,
        """record User:
    name: string
fn find(present: bool) -> Option[User]:
    print(1)
    if present:
        return User { name: `name {2}` }
    return None
fn main() -> None:
    print(find(true)?.name ?? 'none')
    print(find(false)?.name ?? 'none')
""",
        "1\nname 2\n1\nnone\n",
    )


def test_option_safe_method_owns_result_payload(tmp_path):
    run_asan(
        tmp_path,
        """class User:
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
""",
        "true\ntrue\n",
    )


def test_option_safe_method_releases_branch_argument_temporaries(tmp_path):
    run_asan(
        tmp_path,
        """record Holder:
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
""",
        "none\n1\nname 2\n",
    )


def test_option_safe_method_skips_failing_argument_for_none(tmp_path):
    run_asan(
        tmp_path,
        """fn fail() -> Result[int32, string]:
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
""",
        "1\ntrue\ntrue\n",
    )


def test_option_safe_complex_field_keeps_owned_value(tmp_path):
    run_asan(
        tmp_path,
        """record Holder:
    value: complex
fn make() -> Option[Holder]:
    return Holder { value: complex(1.0, 2.0) }
fn main() -> None:
    let value = make()?.value ?? complex(3.0, 4.0)
    print(value == complex(1.0, 2.0))
""",
        "true\n",
    )
