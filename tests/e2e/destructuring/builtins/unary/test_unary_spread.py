"""Builtin spread coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_len_accepts_empty_spreads_around_managed_argument(tmp_path):
    run_asan(
        tmp_path,
        """fn empty(value: int32) -> tuple[]:
    print(value)
    return ()
fn values() -> list[int32]:
    print(2)
    return [1, 2, 3]
fn main() -> None:
    print(len(...empty(1), values(), ...empty(3)))
""",
        "1\n2\n3\n3\n",
    )


def test_unary_builtins_accept_mixed_spreads(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let empty = ()
    print(abs(...empty, -7, ...empty))
    let cursor = iter(...empty, [1, 2], ...empty)
    let first = next(...empty, cursor, ...empty)
    let remaining = to_list(...empty, cursor, ...empty)
    let expected: Result[list[int32], PipelineError] = Ok([2])
    print(remaining == expected)
""",
        "7\ntrue\n",
    )


def test_result_constructors_accept_mixed_spreads(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let empty = ()
    let ok: Result[string, string] = Ok(...empty, `ok {1}`, ...empty)
    let err: Result[string, string] = Err(...empty, `error {2}`, ...empty)
    let expected_ok: Result[string, string] = Ok(`ok {1}`)
    let expected_err: Result[string, string] = Err(`error {2}`)
    print(ok == expected_ok)
    print(err == expected_err)
""",
        "true\ntrue\n",
    )


def test_result_none_spread_evaluates_payload_and_empty_sources(tmp_path):
    run_asan(
        tmp_path,
        """fn empty(value: int32) -> tuple[]:
    print(value)
    return ()
fn payload() -> tuple[None]:
    print(2)
    return (None,)
fn main() -> None:
    let result: Result[None, string] = Ok(...empty(1), ...payload(), ...empty(3))
    let expected: Result[None, string] = Ok(None)
    print(result == expected)
""",
        "1\n2\n3\ntrue\n",
    )


def test_result_constructor_preserves_borrowed_value_across_later_spread(tmp_path):
    run_asan(
        tmp_path,
        """let text = `old {1}`
fn change() -> tuple[]:
    text := `new {2}`
    return ()
fn main() -> None:
    let result: Result[string, string] = Ok(text, ...change())
    let expected: Result[string, string] = Ok(`old {1}`)
    print(result == expected)
    print(text)
""",
        "true\nnew 2\n",
    )


def test_unary_builtin_releases_argument_when_later_spread_fails(tmp_path):
    run_asan(
        tmp_path,
        """fn fail() -> Result[tuple[], string]:
    return Err(`failure {1}`)
fn run() -> Result[int32, string]:
    let size = len([`temporary {2}`], ...(try fail()))
    return Ok(size)
fn main() -> None:
    let result = run()
    let expected: Result[int32, string] = Err(`failure {1}`)
    print(result == expected)
""",
        "true\n",
    )


@pytest.mark.parametrize("call", ["abs(any(-1, 2))", "abs(...empty, ...values)"])
def test_abs_rejects_junction_equally_with_and_without_spread(tmp_path, call):
    result = run_program(
        tmp_path,
        f"""fn main() -> None:
    let empty = ()
    let values = (any(-1, 2),)
    print({call})
""",
    )
    assert result.returncode != 0
    assert "abs expects a numeric argument" in result.stderr


@pytest.mark.parametrize("expression", ["iter(...empty(), values)", "iter(values, ...empty())"])
def test_for_iter_evaluates_mixed_spread(tmp_path, expression):
    run_asan(
        tmp_path,
        f"""fn empty() -> tuple[]:
    print(1)
    return ()
fn main() -> Result[None, PipelineError]:
    let values = [2, 3]
    for value in {expression}:
        print(value)
    return Ok(None)
""",
        "1\n2\n3\n",
    )


def test_list_methods_accept_spread_in_normal_and_safe_calls(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let values = [1, 2]
    print(values.get(...(0,)))
    values.append(...(3,))
    let optional: Option[list[int32]] = values
    optional?.append(...(4,))
    print(optional?.get(...(2,)) ?? 0)
    print(optional?.get(...(3,)) ?? 0)
""",
        "1\n3\n4\n",
    )


def test_collection_len_evaluates_empty_spread(tmp_path):
    run_asan(
        tmp_path,
        """fn empty() -> tuple[]:
    print(1)
    return ()
fn main() -> None:
    let values = [2, 3]
    print(values.len(...empty()))
""",
        "1\n2\n",
    )


def test_array_methods_accept_spread(tmp_path):
    run_asan(
        tmp_path,
        """fn empty() -> tuple[]:
    print(1)
    return ()
fn main() -> None:
    let values = ![2, 3]
    print(values.len(...empty()))
    values.set(...(0, 4))
    print(values.get(...(0,)))
""",
        "1\n2\n4\n",
    )


@pytest.mark.parametrize("constructor", ["Ok", "Err"])
def test_result_constructor_owns_complex_spread_payload(tmp_path, constructor):
    result_type = "Result[complex, string]" if constructor == "Ok" else "Result[string, complex]"
    run_asan(
        tmp_path,
        f"""fn main() -> None:
    let empty = ()
    let result: {result_type} = {constructor}(...empty, ...(2i,))
    let expected: {result_type} = {constructor}(2i)
    print(result == expected)
""",
        "true\n",
    )
