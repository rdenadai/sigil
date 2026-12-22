"""Native effect continuation control flow."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("catch", "expected"),
    [
        ("catch Err('other'):\n        return Ok(0)", "first"),
        ("catch _:\n        let ignored: int32 = try second()\n        return Ok(0)", "second"),
    ],
)
def test_effectful_result_propagation_through_try_matches_pure_abi(tmp_path: Path, catch: str, expected: str) -> None:
    # docs/examples/04-expert/20b-effects-result-catch.sl: errors retain their ABI through try statements.
    body = f"""try:
        let value: int32 = try first()
    {catch}
    return Ok(1)"""
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> int32:
        ...

fn first() -> Result[int32, string]:
    return Err('first')

fn second() -> Result[int32, string]:
    return Err('second')

fn pure() -> Result[int32, string]:
    {body}

fn effectful() -> Result[int32, string] & {{Choice}}:
    {body}

fn main() -> None:
    let plain: Result[int32, string] = pure()
    let handled: Result[int32, string] = handle effectful():
        effect Choice.pick() => resume 0
    let expected: Result[int32, string] = Err('{expected}')
    print(plain == expected)
    print(handled == expected)
""",
        "true\ntrue\n",
    )


@pytest.mark.parametrize(
    ("return_type", "early_return", "late_return", "call", "expected"),
    [
        (
            "int32",
            "return 42",
            "return 7",
            "let value: int32 = handle ready(flag):\n        effect Choice.pick() => resume 0\n    print(value)",
            "cleanup\n42\ncleanup\n7\n",
        ),
        (
            "None",
            "return None",
            "return None",
            "handle ready(flag):\n        effect Choice.pick() => resume 0",
            "cleanup\ncleanup\n",
        ),
    ],
)
def test_effectful_conditional_return_runs_finally_without_suspension(
    tmp_path: Path, return_type: str, early_return: str, late_return: str, call: str, expected: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: effect ABI survives conditional return through finally.
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> int32:
        ...

fn ready(flag: bool) -> {return_type} & {{Choice}}:
    try:
        if flag:
            {early_return}
    finally:
        print('cleanup')
    {late_return}

fn run(flag: bool) -> None:
    {call}
    return None

fn main() -> None:
    run(true)
    run(false)
""",
        expected,
    )


def test_effectful_callable_without_suspension_returns_normally(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn ready() -> int32 & {Choice}:
    return 42

fn main() -> None:
    let result: int32 = handle ready():
        effect Choice.pick() => resume 2
    print(result)
""",
        "42\n",
    )


def test_effectful_none_callable_without_suspension_returns_normally(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn ready() -> None & {Choice}:
    print(1)
    return None

fn main() -> None:
    handle ready():
        effect Choice.pick() => resume 2
    print(2)
""",
        "1\n2\n",
    )


def test_dynamic_cps_effectful_lambda_returns_managed_string(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

fn factory() -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = lambda -> string & {Choice} => perform Choice.read()
    alias := lambda -> string & {Choice} => perform Choice.read()
    return alias

fn main() -> None:
    let operation: Callable[string] & {Choice} = factory()
    let result: string = handle operation():
        effect Choice.read() => resume 'owned'
    print(result)
""",
        "owned\n",
    )


def test_dynamic_cps_lambda_retains_captured_string_snapshot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read(prompt: string) -> string:
        ...

fn factory(label: string) -> (Callable[string] & {Choice}):
    let operation: Callable[string] & {Choice} = lambda -> string & {Choice} => perform Choice.read(label)
    operation := lambda -> string & {Choice} => perform Choice.read(label)
    return operation

fn main() -> None:
    let label: string = 'owned'
    let operation: Callable[string] & {Choice} = factory(label)
    label := 'changed'
    let result: string = handle operation():
        effect Choice.read(prompt):
            let first: string = resume prompt
            let second: string = resume prompt
            return first
    print(result)
    print(label)
""",
        "owned\nchanged\n",
    )


@pytest.mark.parametrize(("resumed", "expected"), [("true", "10\n"), ("false", "20\n")])
def test_dynamic_cps_branches_on_resumed_condition(tmp_path: Path, resumed: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn decide() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    let selected: bool = perform Choice.decide()
    if selected:
        return 10
    else:
        return 20

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.decide() => resume RESUMED
    print(result)
""".replace("RESUMED", resumed),
        expected,
    )


@pytest.mark.parametrize(("resumed", "expected"), [("true", "12\n"), ("false", "20\n")])
def test_dynamic_cps_resumed_branch_performs_again(tmp_path: Path, resumed: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn decide() -> bool:
        ...
    fn next() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let selected: bool = perform Choice.decide()
    if selected:
        return perform Choice.next() + 10
    else:
        return 20

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.decide() => resume RESUMED
        effect Choice.next() => resume 2
    print(result)
""".replace("RESUMED", resumed),
        expected,
    )


def test_dynamic_cps_abort_in_resumed_branch_skips_outer_clause(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn decide() -> bool:
        ...
    fn next() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let selected: bool = perform Choice.decide()
    if selected:
        return perform Choice.next() + 10
    else:
        return 20

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.decide():
            let branch: int32 = resume true
            print(99)
            return branch
        effect Choice.next() => abort 7
    print(result)
""",
        "7\n",
    )


def test_dynamic_cps_multishot_replays_each_conditional_branch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn decide() -> bool:
        ...
    fn next() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let selected: bool = perform Choice.decide()
    if selected:
        return perform Choice.next() + 10
    else:
        return 20

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.decide():
            let first: int32 = resume true
            let second: int32 = resume false
            print(first)
            print(second)
            return first + second
        effect Choice.next() => resume 2
    print(result)
""",
        "12\n20\n32\n",
    )


def test_pure_function_can_contain_fully_handled_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32:
    return handle perform Choice.pick():
        effect Choice.pick() => resume 3

fn main() -> None:
    print(choose())
""",
        "3\n",
    )


def test_sequential_performs_resume_through_both_operations(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    let second: int32 = perform Choice.pick()
    return first + second

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "4\n",
    )


def test_sequential_performs_clone_each_suspended_branch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn again() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    let second: int32 = perform Choice.again()
    return first + second

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
        effect Choice.again():
            let first: int32 = resume 3
            let second: int32 = resume 4
            return first + second
    print(result)
""",
        "9\n11\n20\n",
    )


def test_sequential_multishot_retains_each_managed_frame(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> string:
        ...
    fn second() -> string:
        ...

fn choose(label: string) -> string & {Choice}:
    let prefix: string = perform Choice.first()
    let suffix: string = perform Choice.second()
    return `{label}:{prefix}:{suffix}`

fn main() -> None:
    let label: string = 'owned'
    let result: string = handle choose(label):
        effect Choice.first():
            let one: string = resume 'one'
            let two: string = resume 'two'
            print(one)
            print(two)
            return one
        effect Choice.second():
            let red: string = resume 'red'
            let blue: string = resume 'blue'
            print(red)
            print(blue)
            return red
    print(result)
    print(label)
""",
        "owned:one:red\nowned:one:blue\n"
        "owned:two:red\nowned:two:blue\n"
        "owned:one:red\nowned:two:red\n"
        "owned:one:red\nowned\n",
    )


def test_sequential_performs_run_finally_per_branch_and_original(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        let first: int32 = perform Choice.first()
        let second: int32 = perform Choice.second()
        return first + second
    finally:
        print(1)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.first():
            let one: int32 = resume 1
            let two: int32 = resume 2
            return one + two
        effect Choice.second() => resume 3
    print(result)
""",
        "1\n1\n1\n1\n1\n9\n",
    )


def test_three_sequential_performs_preserve_prior_values(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    let third: int32 = perform Choice.third()
    return first + second + third

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.first() => resume 1
        effect Choice.second() => resume 2
        effect Choice.third() => resume 3
    print(result)
""",
        "6\n",
    )


@pytest.mark.parametrize("cleanup", [False, True])
def test_abort_at_second_perform_exits_outer_handler(tmp_path: Path, cleanup: bool) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
BODY
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.first():
            let branch: int32 = resume 1
            print(99)
            return branch
        effect Choice.second() => abort 7
    print(result)
""".replace(
            "BODY",
            "    try:\n        let first: int32 = perform Choice.first()\n"
            "        let second: int32 = perform Choice.second()\n"
            "        return first + second\n    finally:\n        print(1)\n"
            if cleanup
            else "    let first: int32 = perform Choice.first()\n"
            "    let second: int32 = perform Choice.second()\n"
            "    return first + second\n",
        ),
        "1\n1\n7\n" if cleanup else "7\n",
    )


def test_abort_after_completed_second_resume_skips_outer_clause(tmp_path: Path) -> None:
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

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.first():
            let branch: int32 = resume 1
            print(99)
            return branch
        effect Choice.second():
            let completed: int32 = resume 2
            print(completed)
            abort 7
    print(result)
""",
        "3\n7\n",
    )


def test_abort_at_second_perform_retains_borrowed_string(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> string:
        ...
    fn second() -> string:
        ...

fn choose(label: string) -> string & {Choice}:
    let first: string = perform Choice.first()
    let second: string = perform Choice.second()
    return `{label}:{first}:{second}`

fn main() -> None:
    let text: string = 'owned'
    let result: string = handle choose(text):
        effect Choice.first():
            let branch: string = resume 'one'
            return branch
        effect Choice.second() => abort text
    print(result)
    print(text)
""",
        "owned\nowned\n",
    )


def test_abort_at_third_perform_unwinds_prior_frames(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        let first: int32 = perform Choice.first()
        let second: int32 = perform Choice.second()
        let third: int32 = perform Choice.third()
        return first + second + third
    finally:
        print(1)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.first() => resume 1
        effect Choice.second() => resume 2
        effect Choice.third() => abort 7
    print(result)
""",
        "1\n1\n1\n7\n",
    )


def test_perform_in_condition_selects_branch_for_each_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn decide() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    if perform Choice.decide():
        return 10
    else:
        return 20

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.decide():
            let first: int32 = resume true
            let second: int32 = resume false
            print(first)
            print(second)
            return first + second
    print(result)
""",
        "10\n20\n30\n",
    )


def test_perform_before_conditional_selects_each_resumed_branch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let selected: int32 = perform Choice.pick()
    if selected > 0:
        return selected + 10
    else:
        return 20

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume -1
            print(first)
            print(second)
            return first + second
    print(result)
""",
        "11\n20\n31\n",
    )


def test_perform_before_conditional_retains_borrowed_string_per_branch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> bool:
        ...

fn choose(label: string) -> string & {Choice}:
    let selected: bool = perform Choice.pick()
    if selected:
        return label
    else:
        return 'other'

fn main() -> None:
    let label: string = 'owned'
    let result: string = handle choose(label):
        effect Choice.pick():
            let first: string = resume true
            let second: string = resume false
            print(first)
            print(second)
            return first
    print(result)
    print(label)
""",
        "owned\nother\nowned\nowned\n",
    )


def test_resumed_conditional_performs_in_selected_branch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> bool:
        ...
    fn again() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let selected: bool = perform Choice.pick()
    if selected:
        return perform Choice.again() + 10
    else:
        return 20

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume true
            let second: int32 = resume false
            print(first)
            print(second)
            return first + second
        effect Choice.again() => resume 2
    print(result)
""",
        "12\n20\n32\n",
    )


def test_perform_in_condition_clones_captured_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn decide() -> bool:
        ...

fn fixed() -> int32:
    print(5)
    return 5

fn choose(offset: int32) -> int32 & {Choice}:
    if perform Choice.decide():
        return offset + 10
    else:
        return offset + 20

fn main() -> None:
    let result: int32 = handle choose(fixed()):
        effect Choice.decide():
            let first: int32 = resume true
            let second: int32 = resume false
            return first + second
    print(result)
""",
        "5\n40\n",
    )


def test_perform_in_condition_runs_finally_for_clones_and_original(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn decide() -> bool:
        ...

fn choose(shared: list[int32]) -> int32 & {Choice}:
    try:
        if perform Choice.decide():
            return int32(len(shared))
        else:
            return int32(len(shared)) + 10
    finally:
        shared.append(1)

fn main() -> None:
    let shared: list[int32] = [1]
    let result: int32 = handle choose(shared):
        effect Choice.decide():
            let first: int32 = resume true
            let second: int32 = resume false
            print(first)
            print(second)
            return first + second
    print(result)
    print(len(shared))
""",
        "1\n12\n13\n4\n",
    )


def test_perform_in_condition_returns_owned_string_per_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn decide() -> bool:
        ...

fn choose(label: string) -> string & {Choice}:
    if perform Choice.decide():
        return `{label}:yes`
    else:
        return `{label}:no`

fn main() -> None:
    let label: string = 'owned'
    let done: string = handle choose(label):
        effect Choice.decide():
            let first: string = resume true
            let second: string = resume false
            print(first)
            print(second)
            return first
    print(done)
    print(label)
""",
        "owned:yes\nowned:no\nowned:yes\nowned\n",
    )


def test_perform_in_condition_preserves_list_branch_ownership(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn decide() -> bool:
        ...

fn choose(shared: list[int32]) -> list[int32] & {Choice}:
    if perform Choice.decide():
        return shared
    else:
        return [1, 2]

fn main() -> None:
    let shared: list[int32] = [1]
    let result: list[int32] = handle choose(shared):
        effect Choice.decide():
            let first: list[int32] = resume true
            let second: list[int32] = resume false
            print(len(first))
            print(len(second))
            return first
    print(len(result))
    print(len(shared))
""",
        "1\n2\n1\n1\n",
    )


def test_effectful_condition_call_resumes_into_both_branches(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn decide() -> bool:
        ...

fn condition() -> bool & {Choice}:
    return perform Choice.decide()

fn choose() -> int32 & {Choice}:
    if condition():
        return 10
    else:
        return 20

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.decide():
            let first: int32 = resume true
            let second: int32 = resume false
            return first + second
    print(result)
""",
        "30\n",
    )


@pytest.mark.parametrize(("operator", "expected"), [("==", "10\n20\n30\n"), ("!=", "20\n10\n30\n")])
def test_perform_compared_with_bool_selects_branch_per_resume(tmp_path: Path, operator: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn decide() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    if perform Choice.decide() OP true:
        return 10
    else:
        return 20

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.decide():
            let first: int32 = resume true
            let second: int32 = resume false
            print(first)
            print(second)
            return first + second
    print(result)
""".replace("OP", operator),
        expected,
    )
