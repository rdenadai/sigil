from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_result_try_success_path(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Ok(7)

        fn compute() -> Result[int32, string]:
            let value: int32 = try parse()
            print(value + 1)
            return Ok(value + 1)

        fn main() -> None:
            compute()
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "8\n"


def test_native_result_try_error_path_returns_without_following_code(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Err('bad')

        fn compute() -> Result[int32, string]:
            let value: int32 = try parse()
            print(99)
            return Ok(value + 1)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            let expected: Result[int32, string] = Err('bad')
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\ntrue\n"


def test_native_result_catch_runs_finally_before_continuing(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('bad')
                return Ok(value)
            catch Err(error):
                print('caught')
            finally:
                print('finally')
            return Ok(0)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(0))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "caught\nfinally\ntrue\n"


def test_native_result_unhandled_error_runs_finally_before_propagating(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('bad')
                return Ok(value)
            catch Ok(value):
                print(value)
            finally:
                print('finally')
            return Ok(0)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Err('bad'))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\ntrue\n"


def test_native_result_return_runs_finally_before_returning(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                return Ok(1)
            finally:
                print('finally')

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(1))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\ntrue\n"


def test_native_result_catch_return_runs_finally_before_returning(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('bad')
                return Ok(value)
            catch Err(error):
                return Ok(0)
            finally:
                print('finally')

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(0))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\ntrue\n"


def test_native_result_catch_return_has_finally_cfg_when_body_falls_through(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = 1
            catch Err(error):
                return Ok(0)
            finally:
                print('finally')
            return Ok(1)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(1))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\ntrue\n"


def test_native_result_break_runs_finally_before_leaving_loop(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[None, string]:
            loop true:
                try:
                    break
                finally:
                    print('finally')
            return Ok(None)

        fn main() -> None:
            let result: Result[None, string] = compute()
            print(result == Ok(None))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\ntrue\n"


def test_native_result_managed_success_payload_survives_try(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[list[int32], string]:
            return Ok([1, 2])

        fn compute() -> Result[list[int32], string]:
            let values: list[int32] = try parse()
            return Ok(values)

        fn main() -> None:
            let result: Result[list[int32], string] = compute()
            let expected: Result[list[int32], string] = Ok([1, 2])
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@pytest.mark.parametrize(
    ("constructor", "expected"),
    [("Ok(7)", "Ok(7)"), ("Err(7)", "Err(7)")],
)
def test_native_result_coerces_both_arms(tmp_path: Path, constructor: str, expected: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        fn source() -> Result[int32, int32]:
            return {constructor}

        fn target() -> Result[int64, int64]:
            return source()

        fn main() -> None:
            let result: Result[int64, int64] = target()
            let expected: Result[int64, int64] = {expected}
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@pytest.mark.parametrize(
    ("constructor", "expected"),
    [("Ok(7)", "Ok(7)"), ("Err(7)", "Err(7)")],
)
def test_native_result_coerces_arms_inside_option(tmp_path: Path, constructor: str, expected: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        fn source() -> Option[Result[int32, int32]]:
            return {constructor}

        fn target() -> Option[Result[int64, int64]]:
            return source()

        fn main() -> None:
            let result: Option[Result[int64, int64]] = target()
            let expected: Option[Result[int64, int64]] = {expected}
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_try_inside_branch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Ok(7)

        fn compute(flag: bool) -> Result[int32, string]:
            if flag:
                let value: int32 = try parse()
                return Ok(value + 1)
            return Err('fallback')

        fn main() -> None:
            let result: Result[int32, string] = compute(true)
            let expected: Result[int32, string] = Ok(8)
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_try_error_inside_branch_propagates(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Err('bad')

        fn compute(flag: bool) -> Result[int32, string]:
            if flag:
                let value: int32 = try parse()
                print(99)
                return Ok(value)
            return Err('fallback')

        fn main() -> None:
            let result: Result[int32, string] = compute(true)
            let expected: Result[int32, string] = Err('bad')
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_try_inside_loop_propagates_error(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Err('bad')

        fn compute() -> Result[int32, string]:
            let remaining: int32 = 2
            loop remaining > 0:
                let value: int32 = try parse()
                remaining -= 1
                return Ok(value)
            return Err('fallback')

        fn main() -> None:
            let result: Result[int32, string] = compute()
            let expected: Result[int32, string] = Err('bad')
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_try_succeeds_across_loop_iterations(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Ok(1)

        fn compute() -> Result[int32, string]:
            let remaining: int32 = 2
            let total: int32 = 0
            loop remaining > 0:
                total += try parse()
                remaining -= 1
            return Ok(total)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            let expected: Result[int32, string] = Ok(2)
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@pytest.mark.parametrize(
    ("field_type", "constructor"),
    [("Result[list[int32], string]", "Ok([1, 2])"), ("Result[int32, list[int32]]", "Err([1, 2])")],
)
def test_native_result_record_copy_preserves_managed_arm(tmp_path: Path, field_type: str, constructor: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        record Box:
            value: {field_type}

        fn main() -> None:
            let box: Box = Box {{ value: {constructor} }}
            let copy: Box = box
            let expected: Box = Box {{ value: {constructor} }}
            print(copy == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_managed_error_payload_survives_try(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, list[int32]]:
            return Err([1, 2])

        fn compute() -> Result[int32, list[int32]]:
            let value: int32 = try parse()
            return Ok(value)

        fn main() -> None:
            let result: Result[int32, list[int32]] = compute()
            let expected: Result[int32, list[int32]] = Err([1, 2])
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_direct_try_err_uses_contextual_type(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            let value: int32 = try Err('bad')
            return Ok(value)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            let expected: Result[int32, string] = Err('bad')
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_direct_try_ok_returns_success(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            let value: int32 = try Ok(7)
            return Ok(value + 1)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            let expected: Result[int32, string] = Ok(8)
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_discarded_try_err_propagates(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Err('bad')

        fn compute() -> Result[int32, string]:
            try parse()
            print(99)
            return Ok(1)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            let expected: Result[int32, string] = Err('bad')
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_equality_distinguishes_tags(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn main() -> None:
            let ok: Result[int32, int32] = Ok(1)
            let error: Result[int32, int32] = Err(1)
            print(ok != error)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_typeops_work_in_list_payloads(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn main() -> None:
            let ok: Result[int32, string] = Ok(1)
            let error: Result[int32, string] = Err('bad')
            let values: list[Result[int32, string]] = [ok, error]
            let first: Result[int32, string] = values.get(0)
            let expected: Result[int32, string] = Ok(1)
            print(first == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@pytest.mark.parametrize("constructor", ["Ok(7)", "Err(7)"])
def test_native_result_try_coerces_payloads(tmp_path: Path, constructor: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        fn parse() -> Result[int32, int32]:
            return {constructor}

        fn compute() -> Result[int64, int64]:
            let value: int64 = try parse()
            return Ok(value)

        fn main() -> None:
            let result: Result[int64, int64] = compute()
            let expected: Result[int64, int64] = {constructor}
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_try_local_managed_success_survives_cleanup(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[list[int32], string]:
            return Ok([1, 2])

        fn compute() -> Result[list[int32], string]:
            let result: Result[list[int32], string] = parse()
            let value: list[int32] = try result
            return Ok(value)

        fn main() -> None:
            let result: Result[list[int32], string] = compute()
            let expected: Result[list[int32], string] = Ok([1, 2])
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_lambda_releases_managed_parameter_on_error(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Err('bad')

        fn main() -> None:
            let operation: Callable[list[int32], Result[int32, string]] = lambda values: list[int32] -> Result[int32, string] => try parse()
            let result: Result[int32, string] = operation([1])
            let expected: Result[int32, string] = Err('bad')
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_hash_works_in_set_and_map_keys(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn main() -> None:
            let first: Result[int32, string] = Ok(1)
            let second: Result[int32, string] = Err('bad')
            let unique: set[Result[int32, string]] = {first, first, second}
            let values: map[Result[int32, string], int32] = {first: 7, second: 9}
            print(len(unique) == 2)
            print(values.get(first, 0) == 7)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\ntrue\n"


@pytest.mark.parametrize(
    ("constructor", "field_type"),
    [("Ok(1)", "Result[int32, string]"), ("Err('bad')", "Result[int32, string]")],
)
def test_native_result_record_default_is_contextualized(tmp_path: Path, constructor: str, field_type: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        record Box:
            value: {field_type} = {constructor}

        fn main() -> None:
            let box: Box = Box {{}}
            let expected: Box = Box {{ value: {constructor} }}
            print(box == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@pytest.mark.parametrize(
    ("parse_result", "expected"),
    [("Ok(7)", "Ok(7)"), ("Err('bad')", "Err('bad')")],
)
def test_native_result_try_lambda_invocation(tmp_path: Path, parse_result: str, expected: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        fn parse() -> Result[int32, string]:
            return {parse_result}

        fn main() -> None:
            let operation: Callable[int32, Result[int32, string]] = lambda value: int32 -> Result[int32, string] => try parse()
            let result: Result[int32, string] = operation(0)
            let expected: Result[int32, string] = {expected}
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_lambda_constructor_uses_declared_return_context(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn main() -> None:
            let operation: Callable[int32, Result[int32, string]] = lambda value: int32 -> Result[int32, string] => Ok(1)
            let result: Result[int32, string] = operation(0)
            let expected: Result[int32, string] = Ok(1)
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@pytest.mark.parametrize(
    ("result_type", "initial", "replacement"),
    [
        ("Result[list[int32], string]", "Ok([1])", "Ok([2])"),
        ("Result[int32, list[int32]]", "Err([1])", "Err([2])"),
    ],
)
def test_native_result_managed_overwrite(tmp_path: Path, result_type: str, initial: str, replacement: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        fn main() -> None:
            let value: {result_type} = {initial}
            value := {replacement}
            let expected: {result_type} = {replacement}
            print(value == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"
