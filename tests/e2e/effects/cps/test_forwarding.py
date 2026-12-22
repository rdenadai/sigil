"""Native CPS forwarding through higher-order callables."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_forwarded_addition_preserves_operation_arguments(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: forwarded operations keep arguments.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn inner(value: int32) -> int32 & {Choice}:
    return perform Choice.pick(value)

fn outer(value: int32) -> int32 & {Choice}:
    return inner(value) + 5

fn main() -> None:
    let result: int32 = handle outer(7):
        effect Choice.pick(value) => resume value
    print(result)
""",
        "12\n",
    )


def test_forwarded_addition_handles_distinct_operation_layouts(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: forwarded operations retain their layouts.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first(value: int32) -> int32:
        ...
    fn second(label: string) -> int32:
        ...

fn inner() -> int32 & {Choice}:
    let first: int32 = perform Choice.first(2)
    let second: int32 = perform Choice.second('label')
    return first + second

fn outer() -> int32 & {Choice}:
    return inner() + 5

fn main() -> None:
    let result: int32 = handle outer():
        effect Choice.first(value) => resume value
        effect Choice.second(label) => resume int32(len(label))
    print(result)
""",
        "12\n",
    )


def test_forwarded_addition_handles_distinct_operation_result_types(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: delegated resumes keep operation ABI.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first(value: int32) -> int32:
        ...
    fn second(label: string) -> string:
        ...

fn inner() -> int32 & {Choice}:
    let first: int32 = perform Choice.first(2)
    let second: string = perform Choice.second('label')
    return first + int32(len(second))

fn outer() -> int32 & {Choice}:
    return inner() + 5

fn main() -> None:
    let result: int32 = handle outer():
        effect Choice.first(value) => resume value
        effect Choice.second(label) => resume label
    print(result)
""",
        "12\n",
    )


def test_forwarded_addition_handles_none_operation_result(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: forwarded void operations retain their ABI.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn tick() -> None:
        ...

fn inner() -> int32 & {Choice}:
    perform Choice.tick()
    return 2

fn outer() -> int32 & {Choice}:
    return inner() + 5

fn main() -> None:
    let result: int32 = handle outer():
        effect Choice.tick() => resume None
    print(result)
""",
        "7\n",
    )


def test_wrapper_forwards_unknown_effectful_callable(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn apply(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return callback()

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle apply(operation):
        effect Choice.pick() => resume 2
    print(result)
""",
        "12\n",
    )


def test_wrapper_forwards_argument_to_unknown_callable(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn choose(base: int32) -> int32 & {Choice}:
    return perform Choice.pick(base) + base

fn apply(callback: Callable[int32, int32] & {Choice}, base: int32) -> int32 & {Choice}:
    return callback(base)

fn factory(callback: Callable[int32, int32] & {Choice}) -> (Callable[int32, int32] & {Choice}):
    let alias: Callable[int32, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32, int32] & {Choice} = factory(choose)
    let result: int32 = handle apply(operation, 5):
        effect Choice.pick(value) => resume value + 1
    print(result)
""",
        "11\n",
    )


def test_wrapper_forwards_borrowed_string_through_dynamic_suspension(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read(prompt: string) -> string:
        ...

fn choose(label: string) -> string & {Choice}:
    return perform Choice.read(label)

fn apply(callback: Callable[string, string] & {Choice}, label: string) -> string & {Choice}:
    return callback(label)

fn factory(callback: Callable[string, string] & {Choice}) -> (Callable[string, string] & {Choice}):
    let alias: Callable[string, string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let label: string = 'owned'
    let operation: Callable[string, string] & {Choice} = factory(choose)
    let result: string = handle apply(operation, label):
        effect Choice.read(prompt) => resume prompt
    print(result)
    print(label)
""",
        "owned\nowned\n",
    )


@pytest.mark.parametrize(("choice", "expected"), [("first\n", "7\n"), ("other\n", "27\n")])
def test_wrapper_preserves_multiple_pure_suffix_operations(tmp_path: Path, choice: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn other(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount + 20

fn apply(callback: Callable[int32, int32] & {Choice}, amount: int32) -> int32 & {Choice}:
    return callback(amount)

fn factory(callback: Callable[int32, int32] & {Choice}, flag: bool) -> (Callable[int32, int32] & {Choice}):
    let alias: Callable[int32, int32] & {Choice} = callback
    if flag:
        alias := other
    return alias

fn main() -> None:
    let flag: bool = false
    if input() == 'other':
        flag := true
    let operation: Callable[int32, int32] & {Choice} = factory(choose, flag)
    let result: int32 = handle apply(operation, 5):
        effect Choice.pick() => resume 2
    print(result)
""",
        expected,
        input_data=choice,
    )


@pytest.mark.parametrize(("choice", "expected"), [("first\n", "7\n"), ("other\n", "27\n")])
def test_dynamic_lambda_forwards_effectful_call(tmp_path: Path, choice: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn other(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount + 20

fn factory(callback: Callable[int32, int32] & {Choice}, flag: bool) -> (Callable[int32, int32] & {Choice}):
    let alias: Callable[int32, int32] & {Choice} = callback
    if flag:
        alias := lambda amount: int32 -> int32 & {Choice} => other(amount)
    return alias

fn main() -> None:
    let flag: bool = false
    if input() == 'other':
        flag := true
    let operation: Callable[int32, int32] & {Choice} = factory(choose, flag)
    let result: int32 = handle operation(5):
        effect Choice.pick() => resume 2
    print(result)
""",
        expected,
        input_data=choice,
    )


def test_dynamic_lambda_forwards_captured_string(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read(prompt: string) -> string:
        ...

fn choose(label: string) -> string & {Choice}:
    return perform Choice.read(label)

fn factory(label: string) -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = lambda -> string & {Choice} => choose(label)
    alias := lambda -> string & {Choice} => choose(label)
    return alias

fn main() -> None:
    let label: string = 'owned'
    let operation: Callable[string] & {Choice} = factory(label)
    label := 'changed'
    let result: string = handle operation():
        effect Choice.read(prompt) => resume prompt
    print(result)
    print(label)
""",
        "owned\nchanged\n",
    )


def test_shadowed_alias_dispatches_its_own_runtime_target(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn other() -> int32 & {Choice}:
    return perform Choice.pick() + 20

fn main() -> None:
    let alias: Callable[int32] & {Choice} = choose
    let operation: Callable[int32] & {Choice} = choose
    if true:
        let alias: Callable[int32] & {Choice} = lambda -> int32 & {Choice} => other()
        operation := alias
    let selected: int32 = handle operation():
        effect Choice.pick() => resume 2
    let original: int32 = handle alias():
        effect Choice.pick() => resume 2
    print(selected)
    print(original)
""",
        "22\n12\n",
    )


@pytest.mark.parametrize(
    ("expression", "expected"), [("5 + perform Choice.pick()", "7\n"), ("(perform Choice.pick() + 10) * 2", "24\n")]
)
def test_dynamic_cps_resumes_inside_scalar_expression(tmp_path: Path, expression: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return EXPRESSION

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick() => resume 2
    print(result)
""".replace("EXPRESSION", expression),
        expected,
    )


def test_dynamic_cps_finally_runs_for_clones_and_original(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick() + 10
    finally:
        print(1)

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "1\n1\n1\n23\n",
    )


def test_dynamic_cps_abort_runs_finally_for_completed_clone_and_original(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick() + 10
    finally:
        print(1)

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let completed: int32 = resume 1
            abort 7
    print(result)
""",
        "1\n1\n7\n",
    )


def test_dynamic_cps_wrapper_prefix_runs_once_before_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn apply(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    print(1)
    return callback()

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle apply(operation):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "1\n23\n",
    )


def test_dynamic_cps_finally_releases_discarded_managed_call_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn fresh() -> string:
    return 'owned'

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        fresh()

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick() => resume 2
    print(result)
""",
        "2\n",
    )


def test_dynamic_cps_composes_wrapper_suffix_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn apply_plus(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return callback() + 5

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle apply_plus(operation):
        effect Choice.pick() => resume 2
    print(result)
""",
        "17\n",
    )


def test_dynamic_cps_wrapper_suffix_clones_child_frame_for_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn apply_plus(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return callback() + 5

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle apply_plus(operation):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "33\n",
    )


def test_dynamic_cps_abort_skips_wrapper_suffix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn apply_plus(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return callback() + 5

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle apply_plus(operation):
        effect Choice.pick() => abort 7
    print(result)
""",
        "7\n",
    )


def test_named_cps_wrapper_reorders_arguments_and_maps_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn inner(left: int32, right: int32) -> int32 & {Choice}:
    return perform Choice.pick() + left * 2 + right

fn outer(first: int32, second: int32) -> int32 & {Choice}:
    return inner(second, first) + 5

fn main() -> None:
    let result: int32 = handle outer(1, 3):
        effect Choice.pick() => resume 2
    print(result)
""",
        "14\n",
    )


def test_named_cps_wrapper_evaluates_argument_before_prefix_once(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn fixed() -> int32:
    print(1)
    return 5

fn inner(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn outer(amount: int32) -> int32 & {Choice}:
    print(2)
    return inner(amount)

fn main() -> None:
    let result: int32 = handle outer(fixed()):
        effect Choice.pick() => resume 1
    print(result)
""",
        "1\n2\n6\n",
    )


def test_cps_wrapper_runs_pure_suffix_once_per_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn inner() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn fixed() -> int32:
    print(9)
    return 5

fn outer() -> int32 & {Choice}:
    return inner() + fixed()

fn main() -> None:
    let result: int32 = handle outer():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
""",
        "9\n9\n16\n17\n33\n",
    )


def test_cps_wrapper_composes_multiple_suffix_continuations(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn inner() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn fixed() -> int32:
    print(9)
    return 5

fn outer() -> int32 & {Choice}:
    return inner() + fixed() + 3

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := outer
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(outer)
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "9\n9\n39\n",
    )


def test_pure_wrapper_can_handle_effectful_call_internally(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn inner() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn choose() -> int32:
    return handle inner():
        effect Choice.pick() => resume 2

fn main() -> None:
    print(choose())
""",
        "12\n",
    )


def test_local_effectful_function_suspends_via_callable_abi(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    fn choose() -> int32 & {Choice}:
        return perform Choice.pick() + 10
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "12\n",
    )


def test_local_effectful_function_can_return_without_suspending(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    fn ready() -> int32 & {Choice}:
        return 42
    let result: int32 = handle ready():
        effect Choice.pick() => resume 2
    print(result)
""",
        "42\n",
    )


def test_local_effectful_none_function_can_fall_through_without_suspending(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    fn ready() -> None & {Choice}:
        print(1)
    handle ready():
        effect Choice.pick() => resume 2
    print(2)
""",
        "1\n2\n",
    )


def test_top_level_effectful_none_function_can_fall_through_without_suspending(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn ready() -> None & {Choice}:
    print(1)

fn main() -> None:
    handle ready():
        effect Choice.pick() => resume 2
    print(2)
""",
        "1\n2\n",
    )


def test_local_effectful_function_retains_captured_string(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read(prompt: string) -> string:
        ...

fn main() -> None:
    let label: string = 'owned'
    fn choose() -> string & {Choice}:
        return perform Choice.read(label)
    let operation: Callable[string] & {Choice} = choose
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


def test_local_effectful_function_resumes_into_captured_suffix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let delta: int32 = 5
    fn choose() -> int32 & {Choice}:
        return perform Choice.pick() + delta
    let operation: Callable[int32] & {Choice} = choose
    delta := 10
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(delta)
""",
        "13\n10\n",
    )


def test_cps_wrapper_preserves_child_finally_until_each_branch_finishes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn inner() -> int32 & {Choice}:
    try:
        return perform Choice.pick() + 10
    finally:
        print(1)

fn outer() -> int32 & {Choice}:
    return inner() + 5

fn main() -> None:
    let result: int32 = handle outer():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "1\n1\n1\n33\n",
    )


def test_cps_child_finally_runs_before_deferred_wrapper_suffix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn inner() -> int32 & {Choice}:
    try:
        return perform Choice.pick() + 10
    finally:
        print(1)

fn fixed() -> int32:
    print(9)
    return 5

fn outer() -> int32 & {Choice}:
    return inner() + fixed()

fn main() -> None:
    let result: int32 = handle outer():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "1\n9\n1\n9\n1\n33\n",
    )


def test_dynamic_lambda_maps_captured_integer_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn factory(delta: int32) -> (Callable[int32] & {Choice}):
    let operation: Callable[int32] & {Choice} = lambda -> int32 & {Choice} => choose() + delta
    operation := lambda -> int32 & {Choice} => choose() + delta
    return operation

fn main() -> None:
    let delta: int32 = 5
    let operation: Callable[int32] & {Choice} = factory(delta)
    delta := 10
    let result: int32 = handle operation():
        effect Choice.pick() => resume 2
    print(result)
    print(delta)
""",
        "17\n10\n",
    )
