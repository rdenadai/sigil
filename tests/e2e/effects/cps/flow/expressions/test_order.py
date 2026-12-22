"""Operations nested after a pure expression preserve prefix execution order."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_pure_left_operand_runs_once_before_multishot_right_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> int32 & {Choice}:
    return prefix() + perform Choice.pick()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\n23\n",
    )


def test_pure_call_argument_before_perform_runs_once(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn add(left: int32, right: int32) -> int32:
    return left + right

fn choose() -> int32 & {Choice}:
    return add(prefix(), perform Choice.pick())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\n23\n",
    )


def test_multiple_pure_arguments_are_captured_before_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix(value: int32) -> int32:
    print(value)
    return value

fn add3(first: int32, second: int32, third: int32) -> int32:
    return first + second + third

fn choose() -> int32 & {Choice}:
    return add3(prefix(10), prefix(20), perform Choice.pick())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "10\n20\n63\n",
    )


def test_call_argument_after_perform_runs_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn suffix() -> int32:
    print('suffix')
    return 3

fn add3(first: int32, second: int32, third: int32) -> int32:
    return first + second + third

fn choose() -> int32 & {Choice}:
    return add3(prefix(), perform Choice.pick(), suffix())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\nsuffix\nsuffix\n29\n",
    )


def test_managed_prefix_argument_is_owned_across_cloned_calls(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> string:
    print('prefix')
    return 'owned'

fn add(label: string, value: int32) -> int32:
    return int32(len(label)) + value

fn choose() -> int32 & {Choice}:
    return add(prefix(), perform Choice.pick())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\n13\n",
    )


def test_nested_perform_in_declaration_keeps_pure_prefix_once(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> int32 & {Choice}:
    let value: int32 = prefix() + perform Choice.pick()
    return value + 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\n25\n",
    )


def test_nested_perform_prefix_runs_once_per_outer_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    let second: int32 = prefix() + perform Choice.pick()
    return first + second

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\nprefix\n52\n",
    )


def test_managed_list_prefix_survives_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> list[int32]:
    print('prefix')
    return [1, 2]

fn length_plus(items: list[int32], picked: int32) -> int32:
    return int32(len(items)) + picked

fn choose() -> int32 & {Choice}:
    return length_plus(prefix(), perform Choice.pick())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\n7\n",
    )


def test_two_performs_in_binary_expression_clone_independently(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + perform Choice.pick()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "12\n",
    )


def test_two_performs_in_pure_call_arguments_clone_independently(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn add(first: int32, second: int32) -> int32:
    return first + second

fn choose() -> int32 & {Choice}:
    return add(perform Choice.pick(), perform Choice.pick())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "12\n",
    )


def test_multiple_nested_performs_preserve_each_prefix_scope(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> int32 & {Choice}:
    let first: int32 = prefix() + perform Choice.pick()
    let second: int32 = prefix() + perform Choice.pick()
    return first + second

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\nprefix\nprefix\n92\n",
    )


def test_nested_branch_keeps_prefix_before_perform_once(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose(flag: bool) -> int32 & {Choice}:
    if flag:
        return prefix() + perform Choice.pick()
    else:
        return 0

fn main() -> None:
    let result: int32 = handle choose(true):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\n23\n",
    )


def test_nested_loop_keeps_prefix_once_per_iteration_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for index in 0..2:
        let picked: int32 = prefix() + perform Choice.pick()
        total := total + picked
    return total

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\nprefix\nprefix\n92\n",
    )


def test_nested_perform_in_finally_scope_keeps_prefix_once(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> int32 & {Choice}:
    try:
        return prefix() + perform Choice.pick()
    finally:
        print('cleanup')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\ncleanup\ncleanup\ncleanup\n23\n",
    )


def test_pure_comparison_left_operand_runs_once_before_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> bool & {Choice}:
    return prefix() < perform Choice.pick()

fn factory(callback: Callable[bool] & {Choice}) -> (Callable[bool] & {Choice}):
    let alias: Callable[bool] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[bool] & {Choice} = factory(choose)
    let result: bool = handle operation():
        effect Choice.pick():
            let first: bool = resume 11
            let second: bool = resume 12
            return first == second
    print(result)
""",
        "prefix\ntrue\n",
    )


def test_float_prefix_is_evaluated_once_before_multishot_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Measure:
    fn sample() -> float64:
        ...

fn prefix() -> float64:
    print('prefix')
    return float64(1.5)

fn choose() -> float64 & {Measure}:
    return prefix() + perform Measure.sample()

fn factory(callback: Callable[float64] & {Measure}) -> (Callable[float64] & {Measure}):
    let alias: Callable[float64] & {Measure} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[float64] & {Measure} = factory(choose)
    let result: float64 = handle operation():
        effect Measure.sample():
            let first: float64 = resume float64(2.0)
            let second: float64 = resume float64(3.0)
            return first + second
    print(int32(result))
""",
        "prefix\n8\n",
    )


def test_integer_division_prefix_survives_multishot_right_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 20

fn choose() -> int32 & {Choice}:
    return prefix() // perform Choice.pick()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 2
            let second: int32 = resume 4
            return first + second
    print(result)
""",
        "prefix\n15\n",
    )


def test_remainder_prefix_survives_multishot_right_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 20

fn choose() -> int32 & {Choice}:
    return prefix() % perform Choice.pick()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 3
            let second: int32 = resume 4
            return first + second
    print(result)
""",
        "prefix\n2\n",
    )


def test_shift_prefix_survives_multishot_right_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 5

fn choose() -> int32 & {Choice}:
    return prefix() << perform Choice.pick()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\n30\n",
    )


def test_float_division_prefix_survives_multishot_right_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Measure:
    fn sample() -> float64:
        ...

fn prefix() -> float64:
    print('prefix')
    return float64(20.0)

fn choose() -> float64 & {Measure}:
    return prefix() / perform Measure.sample()

fn main() -> None:
    let result: float64 = handle choose():
        effect Measure.sample():
            let first: float64 = resume float64(2.0)
            let second: float64 = resume float64(4.0)
            return first + second
    print(int32(result))
""",
        "prefix\n15\n",
    )


def test_remainder_suffix_runs_once_per_resumed_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn suffix() -> int32:
    print('suffix')
    return 3

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() % suffix()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 7
            let second: int32 = resume 8
            return first + second
    print(result)
""",
        "suffix\nsuffix\n3\n",
    )


def test_pure_prefix_runs_once_before_effectful_call_operand(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> int32 & {Choice}:
    return prefix() + pick()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\n23\n",
    )


def test_pure_call_argument_prefix_runs_once_before_effectful_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

fn prefix() -> int32:
    print('prefix')
    return 10

fn add(left: int32, right: int32) -> int32:
    return left + right

fn choose() -> int32 & {Choice}:
    return add(prefix(), pick())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\n23\n",
    )


def test_comparison_prefix_runs_once_before_effectful_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> bool & {Choice}:
    return prefix() < pick()

fn main() -> None:
    let result: bool = handle choose():
        effect Choice.pick():
            let first: bool = resume 11
            let second: bool = resume 9
            return first == second
    print(result)
""",
        "prefix\nfalse\n",
    )


def test_pure_call_suffix_runs_per_clone_after_effectful_first_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

fn suffix() -> int32:
    print('suffix')
    return 3

fn add(left: int32, right: int32) -> int32:
    return left + right

fn choose() -> int32 & {Choice}:
    return add(pick(), suffix())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "suffix\nsuffix\n9\n",
    )


def test_nested_binary_prefix_survives_outer_suffix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> int32 & {Choice}:
    return (prefix() + perform Choice.pick()) * 2

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\n46\n",
    )


def test_effectful_call_argument_suspends_before_callee(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn next(value: int32) -> int32:
        ...

fn helper(value: int32) -> int32 & {Choice}:
    return perform Choice.next(value)

fn choose() -> int32 & {Choice}:
    return helper(perform Choice.pick())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
        effect Choice.next(value) => resume value + 3
    print(result)
""",
        "5\n",
    )


def test_managed_prefix_survives_effectful_call_argument_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn next(value: int32) -> int32:
        ...

fn prefix() -> string:
    print('prefix')
    return 'owned'

fn helper(label: string, value: int32) -> int32 & {Choice}:
    return perform Choice.next(int32(len(label)) + value)

fn choose() -> int32 & {Choice}:
    return helper(prefix(), perform Choice.pick())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.next(value) => resume value
    print(result)
""",
        "prefix\n13\n",
    )


def test_omitted_effectful_default_suspends_at_call_site(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn use(value: int32 = perform Choice.pick()) -> int32:
    return value + 1

fn main() -> None:
    let result: int32 = handle use():
        effect Choice.pick() => resume 2
    print(result)
""",
        "3\n",
    )
