"""CPS conditions, nested operations, and Result propagation."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_none_operation_argument_can_suspend(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn log(value: int32) -> None:
        ...

fn choose() -> None & {Choice}:
    perform Choice.log(perform Choice.pick())

fn main() -> None:
    handle choose():
        effect Choice.pick() => resume 7
        effect Choice.log(value):
            print(value)
            return resume None
""",
        "7\n",
    )


def test_effectful_condition_controls_void_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn signal() -> None:
        ...

fn condition() -> bool & {Choice}:
    return true

fn choose() -> None & {Choice}:
    if condition():
        perform Choice.signal()

fn main() -> None:
    handle choose():
        effect Choice.signal():
            print('handled')
            return resume None
""",
        "handled\n",
    )


def test_nested_perform_argument_evaluates_prefix_before_void_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn log(value: int32) -> None:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> None & {Choice}:
    perform Choice.log(prefix() + perform Choice.pick())

fn main() -> None:
    handle choose():
        effect Choice.pick() => resume 2
        effect Choice.log(value):
            print(value)
            return resume None
""",
        "prefix\n12\n",
    )


def test_assert_condition_resumes_before_following_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn ready() -> bool:
        ...
    fn signal() -> None:
        ...

fn choose() -> None & {Choice}:
    assert perform Choice.ready()
    perform Choice.signal()

fn main() -> None:
    handle choose():
        effect Choice.ready() => resume true
        effect Choice.signal():
            print('handled')
            return resume None
""",
        "handled\n",
    )


def test_assert_prefix_is_evaluated_once_before_multishot_condition(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn signal() -> None:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> int32 & {Choice}:
    assert prefix() < perform Choice.pick()
    perform Choice.signal()
    return 7

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 11
            let second: int32 = resume 12
            return first + second
        effect Choice.signal():
            print('handled')
            return resume None
    print(result)
""",
        "prefix\nhandled\nhandled\n14\n",
    )


def test_finite_recursive_none_effect_clones_each_frame(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(depth: int32) -> None & {Choice}:
    if depth > 0:
        perform Choice.pick()
        choose(depth - 1)

fn main() -> None:
    handle choose(2):
        effect Choice.pick():
            print('pick')
            return resume 1
""",
        "pick\npick\n",
    )


def test_handle_perform_in_chained_comparison(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    assert handle (1 < perform Choice.pick() < 10):
        effect Choice.pick() => resume 5
    print('ok')
""",
        "ok\n",
    )


@pytest.mark.parametrize(
    ("left", "expected", "output"),
    [("1", "true", "prefix\neffect\ndone\n"), ("11", "false", "prefix\ndone\n")],
)
def test_chained_comparison_skips_later_perform_after_false_prefix(
    tmp_path: Path, left: str, expected: str, output: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn main() -> None:
    let result: bool = handle (LEFT < prefix() < perform Choice.pick()):
        effect Choice.pick():
            print('effect')
            return resume 20
    assert result == EXPECTED
    print('done')
""".replace("LEFT", left).replace("EXPECTED", expected),
        output,
    )


def test_chained_comparison_captures_middle_before_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn middle() -> int32:
    print('middle')
    return 10

fn main() -> None:
    let result: bool = handle (1 < middle() < perform Choice.pick()):
        effect Choice.pick():
            let first: bool = resume 11
            let second: bool = resume 9
            return first == second
    print(result)
""",
        "middle\nfalse\n",
    )


@pytest.mark.parametrize(("first", "expected"), [("0", "false\n"), ("2", "second\ntrue\n")])
def test_chained_comparison_skips_second_effect_after_false_first(tmp_path: Path, first: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn main() -> None:
    let result: bool = handle (1 < perform Choice.first() < perform Choice.second()):
        effect Choice.first() => resume FIRST
        effect Choice.second():
            print('second')
            return resume 3
    print(result)
""".replace("FIRST", first),
        expected,
    )


def test_four_operand_chain_preserves_two_effectful_suffixes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn main() -> None:
    let result: bool = handle (0 < 1 < perform Choice.first() < perform Choice.second()):
        effect Choice.first():
            print('first')
            return resume 2
        effect Choice.second():
            print('second')
            return resume 3
    print(result)
""",
        "first\nsecond\ntrue\n",
    )


def test_four_operand_chain_runs_last_effect_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn main() -> None:
    let result: bool = handle (0 < 1 < perform Choice.first() < perform Choice.second()):
        effect Choice.first():
            let left: bool = resume 2
            let right: bool = resume 3
            return left == right
        effect Choice.second():
            print('second')
            return resume 4
    print(result)
""",
        "second\nsecond\ntrue\n",
    )


def test_handle_match_expression_with_performed_scrutinee(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let result: int32 = handle (match perform Choice.pick():
        0 => 10
        _ => 20
    ):
        effect Choice.pick() => resume 0
    print(result)
""",
        "10\n",
    )


@pytest.mark.parametrize(("subject", "expected"), [("0", "pick\n2\n"), ("1", "9\n")])
def test_handle_match_only_performs_selected_arm(tmp_path: Path, subject: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let result: int32 = handle (match SUBJECT:
        0 => perform Choice.pick()
        _ => 9
    ):
        effect Choice.pick():
            print('pick')
            return resume 2
    print(result)
""".replace("SUBJECT", subject),
        expected,
    )


@pytest.mark.parametrize(("answer", "expected"), [("Ok(2)", "true\nfalse\n"), ("Err(7)", "false\ntrue\n")])
def test_try_expression_can_resume_result_operation(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[int32, int32]:
        ...

fn choose() -> Result[int32, int32] & {Choice}:
    let value: int32 = try perform Choice.check()
    return Ok(value + 1)

fn main() -> None:
    let result: Result[int32, int32] = handle choose():
        effect Choice.check() => resume ANSWER
    print(result == Ok(3))
    print(result == Err(7))
""".replace("ANSWER", answer),
        expected,
    )


@pytest.mark.parametrize(("answer", "result"), [("Ok(2)", "ok"), ("Err('error')", "error")])
def test_try_result_owned_error_runs_finally_on_both_frames(tmp_path: Path, answer: str, result: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[int32, string]:
        ...

fn choose(label: string) -> Result[int32, string] & {Choice}:
    try:
        let value: int32 = try perform Choice.check()
        return Ok(value + 1)
    finally:
        print(label)

fn main() -> None:
    let result: Result[int32, string] = handle choose('owned'):
        effect Choice.check() => resume ANSWER
    match result:
        Err(error) => print(error)
        _ => print('ok')
""".replace("ANSWER", answer),
        f"owned\nowned\n{result}\n",
    )


def test_standalone_try_expression_propagates_error_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[None, int32]:
        ...

fn choose() -> Result[None, int32] & {Choice}:
    try perform Choice.check()
    return Ok(None)

fn main() -> None:
    let result: Result[None, int32] = handle choose():
        effect Choice.check() => resume Err(7)
    print(result == Err(7))
""",
        "true\n",
    )


def test_try_expression_transfers_owned_success_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[string, string]:
        ...

fn choose() -> Result[string, string] & {Choice}:
    let text: string = try perform Choice.check()
    return Ok(`tag:{text}`)

fn main() -> None:
    let result: Result[string, string] = handle choose():
        effect Choice.check() => resume Ok('owned')
    match result:
        Ok(value) => print(value)
        _ => print('error')
""",
        "tag:owned\n",
    )


def test_try_expression_multishot_runs_cleanup_for_each_frame(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[int32, int32]:
        ...

fn choose(label: string) -> Result[int32, int32] & {Choice}:
    try:
        let value: int32 = try perform Choice.check()
        return Ok(value + 1)
    finally:
        print(label)

fn main() -> None:
    let result: Result[int32, int32] = handle choose('cleanup'):
        effect Choice.check():
            let first: Result[int32, int32] = resume Ok(1)
            let second: Result[int32, int32] = resume Err(7)
            return first
    print(result == Ok(2))
""",
        "cleanup\ncleanup\ncleanup\ntrue\n",
    )


def test_try_expression_propagates_error_from_effectful_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[int32, int32]:
        ...

fn read() -> Result[int32, int32] & {Choice}:
    return perform Choice.check()

fn choose() -> Result[int32, int32] & {Choice}:
    let value: int32 = try read()
    return Ok(value + 1)

fn main() -> None:
    let result: Result[int32, int32] = handle choose():
        effect Choice.check() => resume Err(7)
    print(result == Err(7))
""",
        "true\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("Ok(2)", "true\nfalse\n"), ("Err(7)", "false\ntrue\n")])
def test_try_nested_in_result_constructor_preserves_error(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[int32, int32]:
        ...

fn choose() -> Result[int32, int32] & {Choice}:
    return Ok(try perform Choice.check())

fn main() -> None:
    let result: Result[int32, int32] = handle choose():
        effect Choice.check() => resume ANSWER
    print(result == Ok(2))
    print(result == Err(7))
""".replace("ANSWER", answer),
        expected,
    )


@pytest.mark.parametrize(("answer", "expected"), [("Ok(2)", "true\nfalse\n"), ("Err(7)", "false\ntrue\n")])
def test_try_nested_in_binary_operand_preserves_error(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[int32, int32]:
        ...

fn choose() -> Result[int32, int32] & {Choice}:
    return Ok(1 + try perform Choice.check())

fn main() -> None:
    let result: Result[int32, int32] = handle choose():
        effect Choice.check() => resume ANSWER
    print(result == Ok(3))
    print(result == Err(7))
""".replace("ANSWER", answer),
        expected,
    )


@pytest.mark.parametrize(
    ("answer", "expected"), [("Ok(2)", "prefix\ntrue\nfalse\n"), ("Err(7)", "prefix\nfalse\ntrue\n")]
)
def test_try_nested_in_pure_call_keeps_prefix_once(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[int32, int32]:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn add(left: int32, right: int32) -> int32:
    return left + right

fn choose() -> Result[int32, int32] & {Choice}:
    return Ok(add(prefix(), try perform Choice.check()))

fn main() -> None:
    let result: Result[int32, int32] = handle choose():
        effect Choice.check() => resume ANSWER
    print(result == Ok(12))
    print(result == Err(7))
""".replace("ANSWER", answer),
        expected,
    )


@pytest.mark.parametrize("success_type", ["int32", "int64"])
def test_try_after_resume_widens_error_payload(tmp_path: Path, success_type: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[int32, int32]:
        ...

fn choose() -> Result[VALUE, int64] & {Choice}:
    let value: VALUE = try perform Choice.check()
    return Ok(value)

fn main() -> None:
    let result: Result[VALUE, int64] = handle choose():
        effect Choice.check() => resume Err(7)
    print(result == Err(int64(7)))
""".replace("VALUE", success_type),
        "true\n",
    )


@pytest.mark.parametrize(("flag", "expected"), [("true", "effect\ntrue\n"), ("false", "true\n")])
def test_try_in_ternary_only_runs_selected_effectful_branch(tmp_path: Path, flag: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[int32, int32]:
        ...

fn choose(flag: bool) -> Result[int32, int32] & {Choice}:
    return flag ? Ok(try perform Choice.check()) : Ok(9)

fn main() -> None:
    let result: Result[int32, int32] = handle choose(FLAG):
        effect Choice.check():
            print('effect')
            return resume Err(7)
    print(result == EXPECTED)
""".replace("FLAG", flag).replace("EXPECTED", "Err(7)" if flag == "true" else "Ok(9)"),
        expected,
    )


def test_multishot_handler_reads_outer_local_after_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let selected: int32 = perform Choice.pick()
    return selected + 1

fn main() -> None:
    let ready: int32 = 2
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume ready
            let second: int32 = resume ready
            return first + second
    print(result)
""",
        "6\n",
    )


def test_abort_with_outer_managed_result_retains_returned_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn check() -> Result[list[int32], int32]:
        ...

fn choose() -> Result[list[int32], int32] & {Choice}:
    let selected: Result[list[int32], int32] = perform Choice.check()
    print('suffix')
    return selected

fn main() -> None:
    let ready: Result[list[int32], int32] = Ok([1, 2])
    let result: Result[list[int32], int32] = handle choose():
        effect Choice.check() => abort ready
    match result:
        Ok(values) => print(len(values))
        _ => print('error')
""",
        "2\n",
    )


def test_managed_multishot_handler_reads_outer_string(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

fn choose() -> string & {Choice}:
    let value: string = perform Choice.read()
    return `tag:{value}`

fn main() -> None:
    let ready: string = 'owned'
    let result: string = handle choose():
        effect Choice.read():
            let first: string = resume ready
            let second: string = resume ready
            return first
    print(result)
""",
        "tag:owned\n",
    )


def test_class_multishot_handler_reads_outer_scalar(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 0

    fn new(value: int32):
        self.value := value

fn choose() -> Box & {Choice}:
    let selected: int32 = perform Choice.pick()
    return Box(selected)

fn main() -> None:
    let ready: int32 = 7
    let result: Box = handle choose():
        effect Choice.pick():
            let first: Box = resume ready
            let second: Box = resume ready
            return first
    print(result.value)
""",
        "7\n",
    )


def test_handler_loop_continues_after_outer_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for n in 1..3:
                print(n)
                resume n
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 10
    print(result)
""",
        "1\n2\n99\n",
    )


@pytest.mark.parametrize(
    ("start", "stop", "inclusive", "expected"),
    [
        (1, 3, False, "1\n2\n99\n"),
        (3, 1, False, "3\n2\n99\n"),
        (1, 1, False, "99\n"),
        (2147483647, 2147483647, True, "2147483647\n99\n"),
    ],
)
def test_forwarded_handler_loop_uses_runtime_range_bounds(
    tmp_path: Path, start: int, stop: int, inclusive: bool, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}, start: int32, stop: int32) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for n in startRANGEstop:
                print(n)
                resume n
            return 99

fn main() -> None:
    let result: int32 = handle route(choose, START, STOP):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""".replace("START", str(start))
        .replace("STOP", str(stop))
        .replace("RANGE", "..=" if inclusive else ".."),
        expected,
    )


def test_forwarded_handler_loop_restarts_for_each_outer_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}, stop: int32) -> int32 & {Choice}:
    return handle callback():
        effect Choice.second():
            for n in 1..stop:
                print(n)
                resume n
            return 99

fn main() -> None:
    let result: int32 = handle route(choose, 3):
        effect Choice.first():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.second() => resume 10
    print(result)
""",
        "1\n2\n1\n2\n198\n",
    )


def test_forwarded_handler_loop_keeps_managed_capture_alive(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.second():
            for n in 1..3:
                print(label)
                resume n
            return 99

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 1
        effect Choice.second() => resume 10
    print(result)
""",
        "owned\nowned\n99\n",
    )
