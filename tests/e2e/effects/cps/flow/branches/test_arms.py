"""Selective CPS lowering of optional and chained branches."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_suspending_guard_does_not_replace_shadowed_match_subject(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: guard fallthrough preserves the subject.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn allow() -> bool:
        ...

fn choose(result: Result[int32, string]) -> int32 & {Choice}:
    return match result:
        Ok(result) if perform Choice.allow() => 1
        Err(error) => 2
        _ => 3

fn main() -> None:
    let value: int32 = handle choose(Ok(7)):
        effect Choice.allow() => resume false
    print(value)
""",
        "3\n",
    )


def test_suspending_statement_guard_keeps_shadowed_match_subject(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: match statement guards preserve subjects.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn allow() -> bool:
        ...

fn choose(result: Result[int32, string]) -> int32 & {Choice}:
    match result:
        Ok(result) if perform Choice.allow() => print('wrong')
        Err(error) => print('error')
        _ => print('fallback')
    return 3

fn main() -> None:
    let value: int32 = handle choose(Ok(7)):
        effect Choice.allow() => resume false
    print(value)
""",
        "fallback\n3\n",
    )


@pytest.mark.parametrize(("picked", "expected"), [("2", "7\n"), ("-1", "-1\n")])
def test_effectful_if_without_else_continues_after_branch(tmp_path: Path, picked: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn extra() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    if picked > 0:
        let extra: int32 = perform Choice.extra()
        return picked + extra
    return picked

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume PICKED
        effect Choice.extra() => resume 5
    print(result)
""".replace("PICKED", picked),
        expected,
    )


@pytest.mark.parametrize(("picked", "expected"), [("-1", "-1\n"), ("0", "0\n"), ("2", "7\n")])
def test_effectful_else_if_selects_only_taken_branch(tmp_path: Path, picked: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn extra() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    if picked < 0:
        return -1
    else if picked == 0:
        return 0
    else:
        let extra: int32 = perform Choice.extra()
        return picked + extra

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume PICKED
        effect Choice.extra() => resume 5
    print(result)
""".replace("PICKED", picked),
        expected,
    )


@pytest.mark.parametrize(("answer", "expected"), [("true", "12\n"), ("false", "2\n")])
def test_effectful_else_if_condition_resumes_lazily(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn ready() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    if picked < 0:
        return -1
    else if perform Choice.ready():
        return picked + 10
    else:
        return picked

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
        effect Choice.ready() => resume ANSWER
    print(result)
""".replace("ANSWER", answer),
        expected,
    )


def test_perform_in_match_scrutinee_resumes_each_branch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    return match perform Choice.pick():
        0 => first + 10
        _ => first + 20

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let left: int32 = resume 0
            let right: int32 = resume 1
            return left + right
    print(result)
""",
        "62\n",
    )


def test_effectful_loop_condition_is_reevaluated_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn more(value: int32) -> bool:
        ...

fn choose() -> int32 & {Choice}:
    let total: int32 = perform Choice.pick()
    loop perform Choice.more(total):
        total := total + 1
    return total

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
        effect Choice.more(value) => resume value < 4
    print(result)
""",
        "4\n",
    )


def test_effectful_loop_condition_can_be_only_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn more(value: int32) -> bool:
        ...

fn choose() -> int32 & {Choice}:
    let count: int32 = 0
    loop perform Choice.more(count):
        count := count + 1
    return count

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.more(value) => resume value < 2
    print(result)
""",
        "2\n",
    )


def test_match_arm_perform_resumes_only_selected_arm(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn extra() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    return match picked:
        0 => perform Choice.extra()
        _ => picked + 1

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let left: int32 = resume 0
            let right: int32 = resume 2
            return left + right
        effect Choice.extra() => resume 5
    print(result)
""",
        "8\n",
    )


def test_effectful_match_arm_retains_scalar_binding_across_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn extra() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    return match picked:
        value if value > 0 => perform Choice.extra() + value
        _ => picked

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let left: int32 = resume 0
            let right: int32 = resume 2
            return left + right
        effect Choice.extra() => resume 5
    print(result)
""",
        "7\n",
    )


def test_match_scrutinee_and_selected_arm_both_suspend(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn extra() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    return match perform Choice.pick():
        0 => perform Choice.extra() + first
        _ => first

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let left: int32 = resume 0
            let right: int32 = resume 2
            return left + right
        effect Choice.extra() => resume 5
    print(result)
""",
        "14\n",
    )


def test_effectful_match_statement_resumes_following_work(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    match first:
        0 => perform Choice.second()
        _ => print(99)
    return first + 1

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.first():
            let left: int32 = resume 0
            let right: int32 = resume 2
            return left + right
        effect Choice.second() => resume 3
    print(result)
""",
        "99\n4\n",
    )


def test_match_statement_discards_owned_operation_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn read() -> string:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    match first:
        0 => perform Choice.read()
        _ => print('skipped')
    return first + 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.first() => resume 0
        effect Choice.read() => resume 'owned'
    print(result)
""",
        "1\n",
    )


def test_match_statement_discards_owned_effectful_call_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn read() -> string:
        ...

fn read() -> string & {Choice}:
    return perform Choice.read()

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    match first:
        0 => read()
        _ => print('skipped')
    return first + 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.first() => resume 0
        effect Choice.read() => resume 'owned'
    print(result)
""",
        "1\n",
    )


def test_string_match_statement_preserves_captured_subject(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    match label:
        'owned' => perform Choice.pick()
        _ => print('skipped')
    return int32(len(label)) + first

fn main() -> None:
    let result: int32 = handle choose('owned'):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "26\n",
    )


def test_pure_string_match_releases_literal_pattern(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn choose(value: string) -> int32:
    return match value:
        'owned' => 1
        _ => 2

fn main() -> None:
    print(choose('owned'))
""",
        "1\n",
    )


def test_string_match_guard_releases_untaken_managed_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    match label:
        value if len(value) == 0 => perform Choice.pick()
        _ => print('skipped')
    return first + int32(len(label))

fn main() -> None:
    let result: int32 = handle choose('owned'):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "skipped\nskipped\n13\n",
    )


def test_effectful_match_statement_releases_owned_subject(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn source() -> string:
    return 'owned'

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    match source():
        'owned' => perform Choice.pick()
        _ => print('skipped')
    return first + 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(result)
""",
        "2\n",
    )


def test_effectful_match_guard_retains_binding_after_subject_release(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn source() -> string:
    return 'owned'

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    match source():
        value if len(value) > 0 => perform Choice.pick()
        _ => print('skipped')
    return first + 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(result)
""",
        "2\n",
    )


def test_string_match_expression_selects_effectful_arm(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    return match label:
        'owned' => perform Choice.pick() + first
        _ => first

fn main() -> None:
    let result: int32 = handle choose('owned'):
        effect Choice.pick():
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right
    print(result)
""",
        "12\n",
    )


def test_effectful_string_match_expression_releases_owned_subject(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn source() -> string:
    return 'owned'

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    return match source():
        'owned' => perform Choice.pick() + first
        _ => first

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right
    print(result)
""",
        "12\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("true", "10\n"), ("false", "20\n")])
def test_effectful_match_guard_resumes_selected_or_fallback_arm(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn allow(value: int32) -> bool:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    return match picked:
        0 if perform Choice.allow(picked) => 10
        _ => 20

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick() => resume 0
        effect Choice.allow(value) => resume ANSWER
    print(result)
""".replace("ANSWER", answer),
        expected,
    )


def test_unmatched_pattern_skips_effectful_guard(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn allow() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    return match picked:
        1 if perform Choice.allow() => 10
        _ => 20

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 0
        effect Choice.allow():
            print('unexpected')
            return resume true
    print(result)
""",
        "20\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("true", "source\n6\n"), ("false", "source\n1\n")])
def test_effectful_match_guard_retains_owned_scrutinee(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn allow(value: int32) -> bool:
        ...

fn source() -> string:
    print('source')
    return 'owned'

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    return match source():
        value if perform Choice.allow(int32(len(value))) => int32(len(value)) + picked
        _ => picked

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick() => resume 1
        effect Choice.allow(value) => resume ANSWER
    print(result)
""".replace("ANSWER", answer),
        expected,
    )


@pytest.mark.parametrize(("answer", "expected"), [("true", "chosen\n1\n"), ("false", "fallback\n1\n")])
def test_effectful_match_statement_guard_resumes_correct_arm(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn allow() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    match picked:
        0 if perform Choice.allow() => print('chosen')
        _ => print('fallback')
    return picked + 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 0
        effect Choice.allow() => resume ANSWER
    print(result)
""".replace("ANSWER", answer),
        expected,
    )


@pytest.mark.parametrize(("answer", "expected"), [("true", "source\nchosen\n2\n"), ("false", "source\nfallback\n2\n")])
def test_effectful_match_statement_guard_evaluates_subject_once(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn allow(value: int32) -> bool:
        ...

fn source() -> string:
    print('source')
    return 'owned'

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    match source():
        value if perform Choice.allow(int32(len(value))) => print('chosen')
        _ => print('fallback')
    return picked + 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 1
        effect Choice.allow(value) => resume ANSWER
    print(result)
""".replace("ANSWER", answer),
        expected,
    )


@pytest.mark.parametrize(("answer", "expected"), [("true", "inner\nouter\n1\n"), ("false", "fallback\nouter\n1\n")])
def test_suspending_match_suffix_reads_outer_binding(tmp_path: Path, answer: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: shared continuations preserve lexical scope.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn allow() -> bool:
        ...
fn choose(label: string, subject: string) -> int32 & {Choice}:
    match subject:
        label if perform Choice.allow() => print(label)
        _ => print('fallback')
    print(label)
    return 1
fn main() -> None:
    let outer = input()
    let inner = input()
    let result: int32 = handle choose(outer, inner):
        effect Choice.allow() => resume ANSWER
    print(result)
""".replace("ANSWER", answer),
        expected,
        input_data="outer\ninner\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("true", "7\n"), ("false", "2\n")])
def test_suspending_match_initializer_does_not_write_pattern_binding(tmp_path: Path, answer: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: the initializer publishes its own result.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn accept() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    let value = match 9:
        value if perform Choice.accept() => 7
        _ => 2
    return value
fn main() -> None:
    let result = handle choose():
        effect Choice.accept() => resume ANSWER
    print(result)
""".replace("ANSWER", answer),
        expected,
    )


def test_performed_string_match_subject_stays_owned_through_selected_arm(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> string:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    return match perform Choice.read():
        'owned' => perform Choice.pick() + first
        _ => first

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right
        effect Choice.read() => resume 'owned'
    print(result)
""",
        "12\n",
    )


def test_match_arm_returns_owned_string_from_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> string:
        ...

fn choose() -> string & {Choice}:
    let first: int32 = perform Choice.pick()
    return match first:
        0 => perform Choice.read()
        _ => 'fallback'

fn main() -> None:
    let result: string = handle choose():
        effect Choice.pick():
            let left: string = resume 0
            let right: string = resume 2
            return left
        effect Choice.read() => resume 'owned'
    print(result)
""",
        "owned\n",
    )


def test_if_condition_prefix_runs_once_before_multishot_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> int32 & {Choice}:
    if prefix() < perform Choice.pick():
        return 1
    else:
        return 0

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 11
            let second: int32 = resume 9
            return first + second
    print(result)
""",
        "prefix\n1\n",
    )


def test_else_if_prefix_runs_once_before_multishot_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> int32 & {Choice}:
    if false:
        return 99
    else if prefix() < perform Choice.pick():
        return 1
    else:
        return 0

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 11
            let second: int32 = resume 9
            return first + second
    print(result)
""",
        "prefix\n1\n",
    )


@pytest.mark.parametrize(("call", "extra"), [("apply(operation)", 0), ("apply_plus(operation)", 5), ("apply_bound(operation)", 5)])
@pytest.mark.parametrize(("answer", "base"), [("choose", 18), ("other", 22)])
def test_mutable_callable_branch_dispatches_through_wrapper(tmp_path: Path, call: str, extra: int, answer: str, base: int) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn other() -> int32 & {Choice}:
    return perform Choice.pick() + 20

fn apply(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return callback()

fn apply_plus(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return callback() + 5

fn apply_bound(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let result: int32 = callback()
    return result + 5

fn main() -> None:
    let delta: int32 = 3
    let operation: Callable[int32] & {Choice} = other
    if input() == 'choose':
        operation := lambda -> int32 & {Choice} => choose() + delta * 2
    let result: int32 = handle CALL:
        effect Choice.pick() => resume 2
    print(result)
""".replace("CALL", call),
        f"{base + extra}\n",
        input_data=f"{answer}\n",
    )


@pytest.mark.parametrize(
    ("arm", "looped", "expected"),
    [
        ("total := total + perform Choice.pick()", False, "15\n"),
        ("total := perform Choice.pick()", False, "7\n"),
        ("total := total + perform Choice.pick()", True, "15\n"),
        ("total := perform Choice.pick()", True, "6\n"),
    ],
)
def test_match_arm_assignment_performs(tmp_path: Path, arm: str, looped: bool, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a match arm may assign a performed value.
    body = (
        """    for item in 0..3:
        match item:
            1 => ARM
            _ => total := total + 1
"""
        if looped
        else """    match 1:
        1 => ARM
        _ => total := total + 1
    total := total + 2
"""
    )
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let total: int32 = 8
BODY    return total

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 5
    print(result)
""".replace("BODY", body).replace("ARM", arm),
        expected,
    )


def test_match_assignment_releases_arm_string(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a match value assigned in an effectful function is owned once.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> string & {Choice}:
    let n: int32 = perform Choice.pick()
    let v: string = `none`
    v := match n:
        1 => `{n}!`
        _ => `other`
    return v

fn main() -> None:
    let result: string = handle choose():
        effect Choice.pick():
            let first: string = resume 1
            print(first)
            return resume 2
    print(result)
""",
        "1!\nother\n",
    )
