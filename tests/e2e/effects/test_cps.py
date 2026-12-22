"""Native CPS continuation ABI tests."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_dynamic_cps_forwards_operation_argument_and_retains_parameter(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn choose(base: int32) -> int32 & {Choice}:
    return perform Choice.pick(base) + base

fn factory(callback: Callable[int32, int32] & {Choice}) -> (Callable[int32, int32] & {Choice}):
    let alias: Callable[int32, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation(5):
        effect Choice.pick(selected) => resume selected + 1
    print(result)
""",
        "11\n",
    )


def test_dynamic_cps_clones_parameterized_frame_for_each_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn choose(base: int32) -> int32 & {Choice}:
    return perform Choice.pick(base) + base

fn factory(callback: Callable[int32, int32] & {Choice}) -> (Callable[int32, int32] & {Choice}):
    let alias: Callable[int32, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation(5):
        effect Choice.pick(value):
            let first: int32 = resume value
            let second: int32 = resume value + 1
            return first + second
    print(result)
""",
        "21\n",
    )


def test_dynamic_cps_done_value_can_use_checked_arithmetic(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn ready(base: int32) -> int32 & {Choice}:
    return base + 1

fn factory(callback: Callable[int32, int32] & {Choice}) -> (Callable[int32, int32] & {Choice}):
    let alias: Callable[int32, int32] & {Choice} = callback
    alias := ready
    return alias

fn main() -> None:
    let operation: Callable[int32, int32] & {Choice} = factory(ready)
    let result: int32 = handle operation(2):
        effect Choice.pick() => resume 3
    print(result)
""",
        "3\n",
    )


def test_dynamic_cps_done_value_retains_borrowed_string(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn ready(label: string) -> string & {Choice}:
    return label

fn factory(callback: Callable[string, string] & {Choice}) -> (Callable[string, string] & {Choice}):
    let alias: Callable[string, string] & {Choice} = callback
    alias := ready
    return alias

fn main() -> None:
    let label: string = 'owned'
    let operation: Callable[string, string] & {Choice} = factory(ready)
    let result: string = handle operation(label):
        effect Choice.pick() => resume 'unused'
    print(result)
    print(label)
""",
        "owned\nowned\n",
    )


@pytest.mark.parametrize(("choice", "expected"), [("first\n", "11\n"), ("second\n", "22\n")])
def test_dynamic_cps_selects_matching_operation_clause(tmp_path: Path, choice: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn other() -> int32 & {Choice}:
    return perform Choice.second() + 20

fn select(callback: Callable[int32] & {Choice}, flag: bool) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    if flag:
        alias := other
    return alias

fn main() -> None:
    let flag: bool = false
    if input() == 'second':
        flag := true
    let operation: Callable[int32] & {Choice} = select(choose, flag)
    let result: int32 = handle operation():
        effect Choice.first() => resume 1
        effect Choice.second() => resume 2
    print(result)
""",
        expected,
        input_data=choice,
    )


def test_dynamic_cps_resumes_two_different_operations(tmp_path: Path) -> None:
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

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.first() => resume 1
        effect Choice.second() => resume 2
    print(result)
""",
        "3\n",
    )


def test_dynamic_cps_abort_after_second_operation_discards_frame(tmp_path: Path) -> None:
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

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.first() => resume 1
        effect Choice.second() => abort 7
    print(result)
""",
        "7\n",
    )


def test_dynamic_cps_multishot_across_different_operations(tmp_path: Path) -> None:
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

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.first():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.second() => resume 3
    print(result)
""",
        "9\n",
    )


def test_dynamic_cps_nested_abort_skips_outer_multishot_clause(tmp_path: Path) -> None:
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

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.first():
            let branch: int32 = resume 1
            print(99)
            return branch
        effect Choice.second() => abort 7
    print(result)
""",
        "7\n",
    )


def test_dynamic_cps_returns_owned_string_from_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.read()

fn factory(callback: Callable[string] & {Choice}) -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string] & {Choice} = factory(choose)
    let result: string = handle operation():
        effect Choice.read() => resume 'owned'
    print(result)
""",
        "owned\n",
    )


def test_dynamic_cps_multishot_returns_owned_string(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.read()

fn factory(callback: Callable[string] & {Choice}) -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string] & {Choice} = factory(choose)
    let result: string = handle operation():
        effect Choice.read():
            let first: string = resume 'owned'
            let second: string = resume 'two'
            print(first)
            print(second)
            return first
    print(result)
""",
        "owned\ntwo\nowned\n",
    )


def test_dynamic_cps_resume_borrowed_string_does_not_consume_source(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.read()

fn factory(callback: Callable[string] & {Choice}) -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let shared: string = 'owned'
    let operation: Callable[string] & {Choice} = factory(choose)
    let result: string = handle operation():
        effect Choice.read() => resume shared
    print(result)
    print(shared)
""",
        "owned\nowned\n",
    )


def test_dynamic_cps_abort_preserves_owned_result_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.read()

fn factory(callback: Callable[string] & {Choice}) -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string] & {Choice} = factory(choose)
    let result: string = handle operation():
        effect Choice.read():
            let first: string = resume 'owned'
            abort first
    print(result)
""",
        "owned\n",
    )


def test_dynamic_cps_clones_managed_operation_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read(prompt: string) -> string:
        ...

fn choose(label: string) -> string & {Choice}:
    return perform Choice.read(label)

fn factory(callback: Callable[string, string] & {Choice}) -> (Callable[string, string] & {Choice}):
    let alias: Callable[string, string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let label: string = 'owned'
    let operation: Callable[string, string] & {Choice} = factory(choose)
    let result: string = handle operation(label):
        effect Choice.read(prompt):
            let first: string = resume prompt
            let second: string = resume prompt
            print(first)
            print(second)
            return first
    print(result)
    print(label)
""",
        "owned\nowned\nowned\nowned\n",
    )


def test_dynamic_cps_managed_frame_keeps_creation_time_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read(prompt: string) -> string:
        ...

fn choose(label: string) -> string & {Choice}:
    return perform Choice.read(label)

fn factory(callback: Callable[string, string] & {Choice}) -> (Callable[string, string] & {Choice}):
    let alias: Callable[string, string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let label: string = 'owned'
    let operation: Callable[string, string] & {Choice} = factory(choose)
    let result: string = handle operation(label):
        effect Choice.read(prompt):
            label := 'changed'
            let first: string = resume prompt
            let second: string = resume prompt
            print(first)
            print(second)
            return first
    print(result)
    print(label)
""",
        "owned\nowned\nowned\nchanged\n",
    )


def test_dynamic_cps_invokes_effectful_lambda_without_static_provenance(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn factory() -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = lambda -> int32 & {Choice} => perform Choice.pick()
    alias := lambda -> int32 & {Choice} => perform Choice.pick()
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory()
    let result: int32 = handle operation():
        effect Choice.pick() => resume 2
    print(result)
""",
        "2\n",
    )


def test_cps_resume_clones_heap_captured_parameter(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn fixed() -> int32:
    print(5)
    return 5

fn choose(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn main() -> None:
    let result: int32 = handle choose(fixed()):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
""",
        "5\n6\n7\n13\n",
    )


def test_cps_resume_replays_direct_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "3\n",
    )


def test_cps_resume_retains_managed_string_capture(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    let selected: int32 = perform Choice.pick()
    return `{label}:{selected}`

fn main() -> None:
    let label: string = 'owned'
    let done: string = handle choose(label):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            print(second)
            return first
    print(done)
    print(label)
""",
        "owned:1\nowned:2\nowned:1\nowned\n",
    )


def test_cps_resume_uses_suspended_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    return picked + 10

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
""",
        "11\n12\n23\n",
    )


def test_cps_resume_runs_print_suffix_with_string_capture(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    print(label)
    return `{label}:{picked}`

fn main() -> None:
    let label: string = 'owned'
    let done: string = handle choose(label):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            print(second)
            return first
    print(done)
    print(label)
""",
        "owned\nowned\nowned:1\nowned:2\nowned:1\nowned\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("deep\n", "3\n3\n"), ("shallow\n", "0\n3\n")])
def test_tail_recursive_effectful_call_propagates_suspension(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(remaining: int32) -> int32 & {Choice}:
    if remaining > 0:
        return choose(remaining - 1)
    else:
        return perform Choice.pick()

fn main() -> None:
    let count: int32 = 0
    if input() == 'deep':
        count := 3
    print(count)
    let result: int32 = handle choose(count):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        expected,
        input_data=answer,
    )


@pytest.mark.parametrize(
    ("increment", "answer", "expected"),
    [
        ("1", "deep\n", "3\n4\n5\n9\n"),
        ("1", "shallow\n", "0\n1\n2\n3\n"),
        ("remaining", "deep\n", "3\n7\n8\n15\n"),
        ("remaining", "shallow\n", "0\n1\n2\n3\n"),
    ],
)
def test_non_tail_recursive_effectful_call_clones_parent_frames(
    tmp_path: Path, increment: str, answer: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(remaining: int32) -> int32 & {Choice}:
    if remaining > 0:
        return choose(remaining - 1) + INCREMENT
    else:
        return perform Choice.pick()

fn main() -> None:
    let count: int32 = 0
    if input() == 'deep':
        count := 3
    print(count)
    let result: int32 = handle choose(count):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
""".replace("INCREMENT", increment),
        expected,
        input_data=answer,
    )


def test_recursive_effectful_callable_uses_cps_step(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(remaining: int32) -> int32 & {Choice}:
    if remaining > 0:
        return choose(remaining - 1) + 1
    else:
        return perform Choice.pick()

fn main() -> None:
    let operation: Callable[int32, int32] & {Choice} = choose
    let result: int32 = handle operation(3):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "9\n",
    )


@pytest.mark.parametrize(("choice", "expected"), [("choose\n", "12\n"), ("other\n", "22\n")])
def test_effectful_callable_returned_by_pure_selector(tmp_path: Path, choice: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn other() -> int32 & {Choice}:
    return perform Choice.pick() + 20

fn select(flag: bool) -> (Callable[int32] & {Choice}):
    if flag:
        return choose
    else:
        return other

fn main() -> None:
    let flag: bool = true
    if input() == 'other':
        flag := false
    let operation: Callable[int32] & {Choice} = select(flag)
    let result: int32 = handle operation():
        effect Choice.pick() => resume 2
    print(result)
""",
        expected,
        input_data=choice,
    )


@pytest.mark.parametrize(("choice", "expected"), [("choose\n", "4\n"), ("other\n", "6\n")])
def test_selector_dispatches_recursive_effectful_callable(tmp_path: Path, choice: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(remaining: int32) -> int32 & {Choice}:
    if remaining > 0:
        return choose(remaining - 1) + 1
    else:
        return perform Choice.pick()

fn other(remaining: int32) -> int32 & {Choice}:
    if remaining > 0:
        return other(remaining - 1) + 2
    else:
        return perform Choice.pick()

fn select(flag: bool) -> (Callable[int32, int32] & {Choice}):
    if flag:
        return choose
    else:
        return other

fn main() -> None:
    let flag: bool = true
    if input() == 'other':
        flag := false
    let operation: Callable[int32, int32] & {Choice} = select(flag)
    let result: int32 = handle operation(2):
        effect Choice.pick() => resume 2
    print(result)
""",
        expected,
        input_data=choice,
    )


def test_recursive_cps_frames_share_managed_list_between_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[int32], remaining: int32) -> int32 & {Choice}:
    if remaining > 0:
        return choose(shared, remaining - 1) + 1
    else:
        return perform Choice.pick() + int32(len(shared))

fn main() -> None:
    let shared: list[int32] = [1]
    let result: int32 = handle choose(shared, 3):
        effect Choice.pick():
            let first: int32 = resume 1
            shared.append(9)
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
    print(len(shared))
""",
        "5\n7\n12\n2\n",
    )
